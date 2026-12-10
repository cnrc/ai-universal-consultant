"""Celery-задача записи прайса из ранее загруженного и подтверждённого .xlsx.

Очередь ``imports``. Файл уже лежит в object storage, preview пользователь
видел и подтвердил (см. ``app.services.price_import.service``). Задача:

1. читает файл из storage и ПОВТОРНО валидирует его (не доверяя ничему, что
   пережило подтверждение);
2. одной транзакцией делает bulk upsert товаров, услуг и цен и переводит
   ``price_import`` в ``completed``. Любая ошибка откатывает всё: частичного
   импорта не бывает;
3. ведёт статус ``background_task`` (pending -> processing -> completed/failed)
   в ОТДЕЛЬНОЙ сессии с commit'ами по стадиям, поэтому прогресс виден сразу,
   а откат данных не стирает информацию об ошибке.

Идемпотентность: повторная доставка (acks_late, retry) того же task id после
успеха видит ``state=completed`` и ничего не пишет; повтор после неудачи
выполняет тот же upsert по бизнес-ключам — результат тот же.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import InterfaceError, OperationalError

from app.core.config import settings
from app.core.enums import (
    PriceImportState,
    TaskErrorCode,
    TaskStage,
    TaskType,
)
from app.db.session import SessionLocal
from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.integrations.storage.factory import get_storage_client
from app.models.pricing import PriceImport
from app.services.price_import.bulk import bulk_import, count_existing
from app.services.price_import.parser import PriceImportFileError, parse_and_validate
from app.tasks.celery_app import app
from app.tasks.tenant_limit import TenantSlotUnavailableError, tenant_slot
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)

# Тот же бюджет, что у ожидания tenant-слота (см. tenant_slot).
_MAX_TRANSIENT_RETRIES = 40
_TRANSIENT_RETRY_COUNTDOWN = 15


class _TransientImportError(Exception):
    """Временный сбой (БД/сеть): задачу имеет смысл повторить."""


class _StaleImport(Exception):
    """Сессия импорта уже не принадлежит этой задаче (дубль доставки)."""


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, (OperationalError, InterfaceError, OSError, TimeoutError)):
        return True
    text = str(exc).lower()
    return "deadlock detected" in text or "could not serialize" in text


async def _mark_session_failed(
    customer_id: UUID, import_id: UUID, task_id: str
) -> None:
    """Перевести price_import в failed (только если он ещё подтверждён этой задачей)."""
    async with SessionLocal() as session:
        await session.execute(
            update(PriceImport)
            .where(
                PriceImport.id == import_id,
                PriceImport.customer_id == customer_id,
                PriceImport.task_id == task_id,
                PriceImport.state == PriceImportState.CONFIRMED.value,
            )
            .values(
                state=PriceImportState.FAILED.value,
                finished_at=datetime.now(timezone.utc),
            )
        )
        await session.commit()


async def _finalize_failure(
    *,
    task_id: str,
    customer_id: str,
    import_id: str,
    code: TaskErrorCode,
    message: str,
    stage: Optional[TaskStage],
) -> None:
    cust = UUID(customer_id)
    await _mark_session_failed(cust, UUID(import_id), task_id)
    async with SessionLocal() as session:
        tracker = TaskTracker(
            session=session,
            task_id=task_id,
            type=TaskType.PRICE_IMPORT,
            customer_id=cust,
            resource_id=import_id,
        )
        await tracker.ensure_created()
        await tracker.fail(code=code, message=message, stage=stage)
        await session.commit()


async def _mark_price_import_terminal_failure(
    task_id: str,
    customer_id: str,
    resource_id: str,
) -> None:
    """Финализировать задачу, когда tenant-слот так и не освободился."""
    await _finalize_failure(
        task_id=task_id,
        customer_id=customer_id,
        import_id=resource_id,
        code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
        message="Превышено число попыток получить слот организации; импорт отменён",
        stage=TaskStage.DOWNLOAD,
    )


async def _run_import(*, task_id: str, customer_id: str, import_id: str) -> dict:
    cust = UUID(customer_id)
    imp = UUID(import_id)

    async with SessionLocal() as track_session:
        tracker = TaskTracker(
            track_session,
            task_id,
            TaskType.PRICE_IMPORT,
            cust,
            resource_id=import_id,
        )

        async def commit_tracker() -> None:
            await track_session.commit()

        async def fail(
            code: TaskErrorCode, message: str, stage: TaskStage
        ) -> dict[str, Any]:
            await _mark_session_failed(cust, imp, task_id)
            await tracker.fail(code, message, stage)
            await commit_tracker()
            return {
                "status": "failed",
                "import_id": import_id,
                "code": code.value,
                "message": message,
            }

        await tracker.ensure_created()
        await commit_tracker()

        async with SessionLocal() as read_session:
            record = (
                await read_session.execute(
                    select(PriceImport).where(
                        PriceImport.id == imp, PriceImport.customer_id == cust
                    )
                )
            ).scalar_one_or_none()

        if record is None:
            return await fail(
                TaskErrorCode.IMPORT_NOT_FOUND,
                "Сессия импорта не найдена",
                TaskStage.DOWNLOAD,
            )

        if record.state == PriceImportState.COMPLETED.value:
            # Повторная доставка после успеха: данные уже записаны.
            await tracker.complete(TaskStage.IMPORT_ROWS)
            await commit_tracker()
            return _completed_result(record, already_imported=True)

        if (
            record.task_id != task_id
            or record.state != PriceImportState.CONFIRMED.value
        ):
            logger.warning(
                "Price import %s: task %s is stale (owner task=%s, state=%s)",
                import_id,
                task_id,
                record.task_id,
                record.state,
            )
            await tracker.cancelled(TaskStage.DOWNLOAD)
            await commit_tracker()
            return {"status": "cancelled", "import_id": import_id}

        # --- download -------------------------------------------------------
        await tracker.start(TaskStage.DOWNLOAD)
        await commit_tracker()
        if not record.file_path:
            return await fail(
                TaskErrorCode.IMPORT_FILE_MISSING,
                "У сессии импорта нет сохранённого файла",
                TaskStage.DOWNLOAD,
            )
        try:
            content = await asyncio.to_thread(
                get_storage_client().get_bytes, record.file_path
            )
        except ObjectNotFoundError:
            return await fail(
                TaskErrorCode.IMPORT_FILE_MISSING,
                "Файл импорта не найден в хранилище",
                TaskStage.DOWNLOAD,
            )
        except StorageError as exc:
            if _is_transient(exc):
                raise _TransientImportError(str(exc)) from exc
            return await fail(
                TaskErrorCode.DOWNLOAD_FAILED, str(exc), TaskStage.DOWNLOAD
            )

        # --- parse + validate ----------------------------------------------
        await tracker.progress(10, TaskStage.PARSE)
        await commit_tracker()
        try:
            result = await asyncio.to_thread(
                parse_and_validate,
                content,
                max_rows=settings.PRICING_IMPORT_MAX_ROWS,
                max_uncompressed_size=settings.PRICING_IMPORT_MAX_UNCOMPRESSED_SIZE,
                max_reported_errors=settings.PRICING_IMPORT_MAX_REPORTED_ERRORS,
            )
        except PriceImportFileError as exc:
            return await fail(TaskErrorCode.PARSE_ERROR, exc.message, TaskStage.PARSE)

        await tracker.progress(30, TaskStage.VALIDATE)
        await commit_tracker()
        if result.error_rows > 0:
            first = result.errors[0] if result.errors else None
            detail = f" (строка {first.row}, колонка {first.column})" if first else ""
            return await fail(
                TaskErrorCode.VALIDATION_FAILED,
                f"В файле есть ошибки в {result.error_rows} строках{detail}",
                TaskStage.VALIDATE,
            )

        # --- bulk import: одна транзакция ----------------------------------
        await tracker.progress(40, TaskStage.IMPORT_ROWS)
        await commit_tracker()
        try:
            async with SessionLocal() as data_session:
                async with data_session.begin():
                    created, updated = await count_existing(
                        data_session, cust, result.valid_rows
                    )
                    counts = await bulk_import(
                        data_session,
                        cust,
                        result.valid_rows,
                        chunk_size=settings.PRICING_IMPORT_BULK_CHUNK_SIZE,
                    )
                    done = await data_session.execute(
                        update(PriceImport)
                        .where(
                            PriceImport.id == imp,
                            PriceImport.customer_id == cust,
                            PriceImport.task_id == task_id,
                            PriceImport.state == PriceImportState.CONFIRMED.value,
                        )
                        .values(
                            state=PriceImportState.COMPLETED.value,
                            total_rows=result.total_rows,
                            new_rows=created,
                            update_rows=updated,
                            finished_at=datetime.now(timezone.utc),
                        )
                        .returning(PriceImport.id)
                    )
                    if done.scalar_one_or_none() is None:
                        raise _StaleImport()  # откат всей записи
        except _StaleImport:
            await tracker.cancelled(TaskStage.IMPORT_ROWS)
            await commit_tracker()
            return {"status": "cancelled", "import_id": import_id}
        except Exception as exc:
            if _is_transient(exc):
                raise _TransientImportError(str(exc)) from exc
            logger.exception("Price import %s failed", import_id)
            return await fail(
                TaskErrorCode.UNEXPECTED_ERROR, str(exc), TaskStage.IMPORT_ROWS
            )

        await tracker.complete(TaskStage.IMPORT_ROWS)
        await commit_tracker()
        return {
            "status": "completed",
            "import_id": import_id,
            "total": result.total_rows,
            "created": created,
            "updated": updated,
            "products": counts["products"],
            "services": counts["services"],
            "already_imported": False,
        }


def _completed_result(record: PriceImport, *, already_imported: bool) -> dict:
    return {
        "status": "completed",
        "import_id": str(record.id),
        "total": record.total_rows,
        "created": record.new_rows,
        "updated": record.update_rows,
        "already_imported": already_imported,
    }


@app.task(
    bind=True,
    name="app.tasks.prices.import_price_file",
    time_limit=1200,
    soft_time_limit=1140,
)
def import_price_file(self, customer_id: str, import_id: str) -> dict:
    task_id = self.request.id

    async def _process():
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _run_import(
                task_id=task_id, customer_id=customer_id, import_id=import_id
            )

    try:
        return asyncio.run(_process())
    except TenantSlotUnavailableError:
        asyncio.run(
            _mark_price_import_terminal_failure(
                task_id=task_id,
                customer_id=customer_id,
                resource_id=import_id,
            )
        )
        raise
    except self.MaxRetriesExceededError:
        try:
            asyncio.run(
                _mark_price_import_terminal_failure(
                    task_id=task_id,
                    customer_id=customer_id,
                    resource_id=import_id,
                )
            )
        except Exception:
            logger.exception("Не удалось пометить import_price_file как failed")
        raise
    except _TransientImportError as exc:
        if self.request.retries >= _MAX_TRANSIENT_RETRIES:
            asyncio.run(
                _finalize_failure(
                    task_id=task_id,
                    customer_id=customer_id,
                    import_id=import_id,
                    code=TaskErrorCode.UNEXPECTED_ERROR,
                    message=f"Временный сбой не прошёл за {_MAX_TRANSIENT_RETRIES} попыток: {exc}",
                    stage=TaskStage.IMPORT_ROWS,
                )
            )
            return {"status": "failed", "import_id": import_id, "message": str(exc)}
        # Данные откатились целиком, повтор безопасен (upsert по бизнес-ключу).
        raise self.retry(
            exc=exc,
            countdown=_TRANSIENT_RETRY_COUNTDOWN,
            max_retries=_MAX_TRANSIENT_RETRIES,
        )
