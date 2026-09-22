import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from celery import shared_task

from app.core.config import settings
from app.core.enums import DocumentErrorCode, TaskErrorCode, TaskStage, TaskType
from app.db.session import SessionLocal
from app.models.phase2 import KnowledgeDocument
from app.repositories.tasks import AsyncTaskRepository
from app.tasks.tenant_limit import release_tenant_slot

logger = logging.getLogger(__name__)

_STAGE_TO_CODE = {
    TaskStage.PARSE: DocumentErrorCode.PARSE_ERROR,
    TaskStage.CHUNK: DocumentErrorCode.CHUNK_ERROR,
    TaskStage.EMBED: DocumentErrorCode.EMBEDDING_FAILED,
    TaskStage.INDEX: DocumentErrorCode.INDEX_ERROR,
}


async def _reconcile() -> int:
    threshold = datetime.now(timezone.utc) - timedelta(
        seconds=settings.CELERY_TASK_STALE_TIMEOUT
    )
    released = 0
    # Слот на тенанта может быть представлен несколькими stale-строками
    # (агрегатная root-строка + собственная child-строка stage-задачи) —
    # release делаем не чаще одного раза на тенанта за прогон, иначе
    # счётчик слотов уйдёт в минус.
    released_customers: set[str] = set()
    async with SessionLocal() as session:
        repo = AsyncTaskRepository(session)
        stale = await repo.find_stale_processing(threshold)
        for t in stale:
            if t.type == TaskType.DOCUMENT_INDEXING.value and t.resource_id:
                doc = await session.get(KnowledgeDocument, UUID(t.resource_id))
                if doc is not None:
                    doc.status = "failed"
                    doc.error_code = _STAGE_TO_CODE[TaskStage(t.stage)]
                    doc.error_message = "Task staled"
                    customer_key = str(doc.customer_id)
                    if customer_key not in released_customers:
                        try:
                            await release_tenant_slot(customer_id=customer_key)
                            released_customers.add(customer_key)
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
