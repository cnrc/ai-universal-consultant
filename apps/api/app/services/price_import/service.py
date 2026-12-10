"""Сервис импорта прайса: upload -> parsing -> validation -> preview -> confirm.

Принцип: пока пользователь не подтвердил импорт, таблицы product / service /
price_item не затрагиваются — на preview выполняются только SELECT'ы, а в БД
создаётся лишь служебная запись price_import с результатом валидации.
Файл лежит в object storage; Celery-задача перечитывает и заново валидирует
его перед записью, поэтому она не зависит от состояния API-процесса.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import PriceImportErrorCode, PriceImportState, TaskType
from app.integrations.storage.exceptions import StorageError
from app.integrations.storage.paths import StorageCategory, build_object_key
from app.models.pricing import PriceImport
from app.models.tasks import BackgroundTask
from app.repositories.tasks import AsyncTaskRepository
from app.services.price_import.bulk import count_existing
from app.services.price_import.parser import (
    PriceImportFileError,
    parse_and_validate,
)
from app.tasks.prices import import_price_file

logger = logging.getLogger(__name__)

ALLOWED_EXTENSION = ".xlsx"
_XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Браузеры и HTTP-клиенты нередко отдают для .xlsx octet-stream или zip —
# это допустимо. Заведомо «не те» типы (csv, legacy xls, pdf...) отсекаем.
_ACCEPTED_CONTENT_TYPES = {
    _XLSX_CONTENT_TYPE,
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
    "",
}


def _size_label(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size // (1024 * 1024)} МБ"
    if size >= 1024:
        return f"{size // 1024} КБ"
    return f"{size} Б"


def _file_error_http_status(code: PriceImportErrorCode) -> int:
    if code == PriceImportErrorCode.FILE_TOO_LARGE:
        return status.HTTP_413_CONTENT_TOO_LARGE
    if code == PriceImportErrorCode.UNSUPPORTED_FORMAT:
        return status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    return status.HTTP_422_UNPROCESSABLE_ENTITY


def http_error_from_file_error(exc: PriceImportFileError) -> HTTPException:
    return HTTPException(
        status_code=_file_error_http_status(exc.code),
        detail={
            "code": exc.code.value,
            "message": exc.message,
            "errors": [e.as_dict() for e in exc.errors],
        },
    )


def _http_error(code: int, error_code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=code, detail={"code": error_code, "message": message}
    )


class PriceImportService:
    def __init__(self, db: AsyncSession, storage_client) -> None:
        self.db = db
        self.storage_client = storage_client

    # ------------------------------------------------------------------ upload

    async def upload(
        self, *, customer_id: UUID, user_id: Optional[UUID], file: UploadFile
    ) -> PriceImport:
        """Принять .xlsx, разобрать, провалидировать, вернуть preview-сессию.

        Не пишет в product/service/price_item. Невалидный по структуре файл
        отклоняется до любых записей (ни в БД, ни в storage).
        """
        file_name = os.path.basename(file.filename or "price.xlsx")
        ext = os.path.splitext(file_name)[1].lower()
        if ext != ALLOWED_EXTENSION:
            hint = (
                " Формат .xls не поддерживается — сохраните файл как .xlsx."
                if ext == ".xls"
                else ""
            )
            raise _http_error(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                PriceImportErrorCode.UNSUPPORTED_FORMAT.value,
                f"Допустим только формат {ALLOWED_EXTENSION}.{hint}",
            )

        content_type = (file.content_type or "").split(";")[0].strip().lower()
        if content_type not in _ACCEPTED_CONTENT_TYPES:
            raise _http_error(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                PriceImportErrorCode.UNSUPPORTED_FORMAT.value,
                f"Тип файла «{content_type}» не соответствует .xlsx.",
            )

        content = await self._read_limited(file)

        try:
            result = await run_in_threadpool(
                parse_and_validate,
                content,
                max_rows=settings.PRICING_IMPORT_MAX_ROWS,
                max_uncompressed_size=settings.PRICING_IMPORT_MAX_UNCOMPRESSED_SIZE,
                max_reported_errors=settings.PRICING_IMPORT_MAX_REPORTED_ERRORS,
            )
        except PriceImportFileError as exc:
            raise http_error_from_file_error(exc) from exc

        new_rows, update_rows = await count_existing(
            self.db, customer_id, result.valid_rows
        )

        import_id = uuid4()
        object_key: Optional[str] = None
        # Файл с ошибками подтвердить нельзя — в хранилище он не нужен.
        if result.error_rows == 0:
            object_key = build_object_key(
                customer_id=customer_id,
                category=StorageCategory.PRICES,
                file_name=f"{import_id}{ALLOWED_EXTENSION}",
            )
            try:
                await run_in_threadpool(
                    self.storage_client.put_bytes,
                    key=object_key,
                    data=content,
                    content_type=_XLSX_CONTENT_TYPE,
                )
            except StorageError as exc:
                logger.error("Price import storage put failed: %s", exc)
                raise _http_error(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "storage_unavailable",
                    "Не удалось сохранить файл. Повторите попытку позже.",
                ) from exc

        record = PriceImport(
            id=import_id,
            customer_id=customer_id,
            created_by_user_id=user_id,
            file_name=file_name[:255],
            file_path=object_key,
            file_size=len(content),
            file_sha256=hashlib.sha256(content).hexdigest(),
            state=PriceImportState.PREVIEWED.value,
            total_rows=result.total_rows,
            new_rows=new_rows,
            update_rows=update_rows,
            error_rows=result.error_rows,
            errors=[e.as_dict() for e in result.errors],
            errors_truncated=result.errors_truncated,
            ignored_columns=result.ignored_columns,
            expires_at=datetime.now(timezone.utc)
            + timedelta(seconds=settings.PRICING_IMPORT_PREVIEW_TTL_SECONDS),
        )
        self.db.add(record)
        try:
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            logger.exception("Failed to save price import %s", import_id)
            if object_key is not None:
                await self._delete_object_quietly(object_key)
            raise _http_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "internal_error",
                "Не удалось сохранить сессию импорта.",
            ) from None
        await self.db.refresh(record)
        return record

    async def _read_limited(self, file: UploadFile) -> bytes:
        max_size = settings.PRICING_IMPORT_MAX_FILE_SIZE
        data = bytearray()
        while chunk := await file.read(1024 * 1024):
            data.extend(chunk)
            if len(data) > max_size:
                raise _http_error(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    PriceImportErrorCode.FILE_TOO_LARGE.value,
                    f"Файл слишком большой. Максимальный размер: {_size_label(max_size)}.",
                )
        if not data:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                PriceImportErrorCode.EMPTY_FILE.value,
                "Файл пуст.",
            )
        return bytes(data)

    async def _delete_object_quietly(self, key: str) -> None:
        try:
            await run_in_threadpool(self.storage_client.delete_object, key=key)
        except StorageError:
            logger.critical("Failed to delete orphan price import object %s", key)

    # --------------------------------------------------------------------- get

    async def get(self, *, customer_id: UUID, import_id: UUID) -> PriceImport:
        record = (
            await self.db.execute(
                select(PriceImport).where(
                    PriceImport.id == import_id,
                    PriceImport.customer_id == customer_id,
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise _http_error(
                status.HTTP_404_NOT_FOUND, "import_not_found", "Импорт не найден."
            )
        return record

    # ----------------------------------------------------------------- confirm

    async def confirm(
        self, *, customer_id: UUID, import_id: UUID
    ) -> tuple[PriceImport, str]:
        """Подтвердить импорт и поставить задачу в очередь ``imports``.

        Идемпотентно: повторное подтверждение уже подтверждённого/завершённого
        импорта возвращает ту же задачу и ничего не ставит в очередь повторно.
        Из ``failed`` подтверждение запускает импорт заново (данные прайса при
        падении не менялись, файл остался в storage).
        """
        record = await self.get(customer_id=customer_id, import_id=import_id)
        state = PriceImportState(record.state)

        if state in (PriceImportState.CONFIRMED, PriceImportState.COMPLETED):
            assert record.task_id is not None
            return record, record.task_id

        if record.error_rows > 0:
            raise _http_error(
                status.HTTP_409_CONFLICT,
                PriceImportErrorCode.INVALID_VALUE.value,
                f"В файле есть ошибки ({record.error_rows} строк): импорт невозможен. "
                "Исправьте файл и загрузите его заново — частичный импорт не выполняется.",
            )

        now = datetime.now(timezone.utc)
        if state == PriceImportState.PREVIEWED and record.expires_at <= now:
            raise _http_error(
                status.HTTP_410_GONE,
                "import_expired",
                "Срок действия preview истёк. Загрузите файл заново.",
            )

        task_id = str(uuid4())
        # Атомарный «захват»: только один из параллельных confirm выиграет.
        claimed = await self.db.execute(
            update(PriceImport)
            .where(
                PriceImport.id == import_id,
                PriceImport.customer_id == customer_id,
                PriceImport.state == state.value,
                PriceImport.error_rows == 0,
            )
            .values(
                state=PriceImportState.CONFIRMED.value,
                task_id=task_id,
                confirmed_at=now,
                finished_at=None,
            )
            .returning(PriceImport.id)
        )
        if claimed.scalar_one_or_none() is None:
            await self.db.rollback()
            # Параллельный confirm успел раньше — отдаём его задачу.
            self.db.expire_all()
            fresh = await self.get(customer_id=customer_id, import_id=import_id)
            if (
                fresh.state
                in (
                    PriceImportState.CONFIRMED.value,
                    PriceImportState.COMPLETED.value,
                )
                and fresh.task_id
            ):
                return fresh, fresh.task_id
            raise _http_error(
                status.HTTP_409_CONFLICT,
                "import_state_conflict",
                "Состояние импорта изменилось. Обновите страницу.",
            )
        # Строка задачи создаётся в той же транзакции, что и «захват»: статус
        # pending виден сразу, а воркер не конкурирует за создание строки.
        await AsyncTaskRepository(self.db).create(
            task_id, TaskType.PRICE_IMPORT, customer_id, str(import_id)
        )
        await self.db.commit()

        try:
            import_price_file.apply_async(
                args=[str(customer_id), str(import_id)],
                task_id=task_id,
                queue="imports",
            )
        except Exception as exc:
            logger.exception("Failed to enqueue price import %s", import_id)
            # Брокер недоступен: откатываем «захват», чтобы можно было повторить.
            await self.db.execute(
                update(PriceImport)
                .where(
                    PriceImport.id == import_id,
                    PriceImport.task_id == task_id,
                    PriceImport.state == PriceImportState.CONFIRMED.value,
                )
                .values(state=state.value, task_id=None, confirmed_at=None)
            )
            await self.db.execute(
                delete(BackgroundTask).where(BackgroundTask.id == task_id)
            )
            await self.db.commit()
            raise _http_error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "queue_unavailable",
                "Очередь импорта недоступна. Повторите подтверждение позже.",
            ) from exc

        await self.db.refresh(record)
        return record, task_id
