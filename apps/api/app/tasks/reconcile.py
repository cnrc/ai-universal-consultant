import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from celery import shared_task

from app.core.config import settings
from app.core.enums import (
    DocumentErrorCode,
    DocumentStatus,
    PriceImportState,
    TaskErrorCode,
    TaskStage,
    TaskType,
)
from app.db.session import SessionLocal
from app.models.phase2 import KnowledgeDocument
from app.models.pricing import PriceImport
from app.repositories.tasks import AsyncTaskRepository
from app.tasks.tenant_limit import force_release_tenant_slot

logger = logging.getLogger(__name__)

_STAGE_TO_CODE = {
    TaskStage.PARSE: DocumentErrorCode.PARSE_ERROR,
    TaskStage.CHUNK: DocumentErrorCode.CHUNK_ERROR,
    TaskStage.EMBED: DocumentErrorCode.EMBEDDING_FAILED,
    TaskStage.INDEX: DocumentErrorCode.INDEX_ERROR,
}

_STATUS_TO_ACTIVE_STAGE = {
    DocumentStatus.PARSING: TaskStage.PARSE,
    DocumentStatus.CHUNKING: TaskStage.CHUNK,
    DocumentStatus.EMBEDDING: TaskStage.EMBED,
    DocumentStatus.INDEXING: TaskStage.INDEX,
}


def _matching_active_stage(doc_status: str, task_stage: str | None) -> TaskStage | None:
    """Активная стадия документа, если зависшая задача ей соответствует.

    None означает, что документ уже ушёл дальше этой стадии (ready/failed),
    стоит на другой стадии, либо соответствие не удалось установить из-за
    stage=NULL/значения вне TaskStage. Это защищает от сценария, когда
    child-строку не удалось закрыть (см. ``_complete_child_task_row`` в
    ``app/tasks/indexer.py``, который глотает ошибки записи), пайплайн при этом
    дошёл до конца, а reconcile через timeout откатывал готовый документ в
    failed.
    """
    if task_stage is None:
        return None
    try:
        active = _STATUS_TO_ACTIVE_STAGE[DocumentStatus(doc_status)]
        candidate = TaskStage(task_stage)
    except (ValueError, KeyError):
        return None
    return active if candidate == active else None


async def _reconcile_price_import(session, task) -> PriceImportState | None:
    """Синхронизировать сессию импорта прайса с зависшей задачей.

    Запись данных идёт одной транзакцией, поэтому состояний «наполовину»
    не бывает: либо ``completed``, либо ничего не записано. Для не
    завершённой сессии ставим ``failed`` — пользователь сможет повторить
    confirm (файл остался в storage). Возвращает фактическое состояние.
    """
    try:
        imp_id = UUID(task.resource_id)
    except ValueError:
        return None
    record = await session.get(PriceImport, imp_id)
    if record is None or record.task_id != task.id:
        return None
    if record.state == PriceImportState.CONFIRMED.value:
        record.state = PriceImportState.FAILED.value
        record.finished_at = datetime.now(timezone.utc)
        return PriceImportState.FAILED
    return PriceImportState(record.state)


async def _reconcile() -> int:
    threshold = datetime.now(timezone.utc) - timedelta(
        seconds=settings.CELERY_TASK_STALE_TIMEOUT
    )
    released = 0
    async with SessionLocal() as session:
        repo = AsyncTaskRepository(session)
        stale = await repo.find_stale_processing(threshold)
        for t in stale:
            if t.type == TaskType.PRICE_IMPORT.value and t.resource_id:
                imp = await _reconcile_price_import(session, t)
                if imp is PriceImportState.COMPLETED:
                    # Данные уже записаны (воркер упал до закрытия строки
                    # задачи) — задача не «зависла», а завершена.
                    await repo.mark_completed(t.id, t.stage)
                    continue
            if t.type == TaskType.DOCUMENT_INDEXING.value and t.resource_id:
                doc = await session.get(KnowledgeDocument, UUID(t.resource_id))
                if doc is None:
                    logger.info(
                        "Stale task %s: document %s not found, task row only",
                        t.id,
                        t.resource_id,
                    )
                else:
                    active_stage = _matching_active_stage(doc.status, t.stage)
                    if active_stage is not None:
                        doc.status = DocumentStatus.FAILED.value
                        doc.error_code = _STAGE_TO_CODE[active_stage]
                        doc.error_message = "Task staled"
                        doc.finished_at = datetime.now(timezone.utc)
                    else:
                        logger.info(
                            "Stale task %s (stage=%s) skipped: document %s is in "
                            "status %r, the stage has already been left",
                            t.id,
                            t.stage,
                            t.resource_id,
                            doc.status,
                        )
                if doc is not None:
                    try:
                        # Force-release по owner_id (Celery id): снимает capacity
                        # только если эта задача реально держала слот; идемпотентен
                        # рядом с finally живого worker'а (DECR ровно один раз).
                        if await force_release_tenant_slot(
                            customer_id=str(doc.customer_id), owner_id=t.id
                        ):
                            released += 1
                    except Exception:
                        logger.warning(
                            "Failed to release tenant slot for stale task %s",
                            t.id,
                            exc_info=True,
                        )
            await repo.mark_failed(
                task_id=t.id,
                error_code=TaskErrorCode.TASK_STUCK.value,
                error_message="Задача зависла в processing (timeout)",
                stage=t.stage,
            )
        await session.commit()
        if released:
            logger.info("Released %d tenant slots for stale tasks", released)
        return len(stale)


@shared_task(name="tasks.reconcile_stale_background_tasks")
def reconcile_stale_background_tasks() -> int:
    return asyncio.run(_reconcile())
