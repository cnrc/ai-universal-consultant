import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from celery import shared_task

from app.core.config import settings
from app.core.enums import TaskErrorCode, TaskType
from app.db.session import SessionLocal
from app.models.phase2 import KnowledgeDocument
from app.repositories.tasks import AsyncTaskRepository
from app.tasks.tenant_limit import release_tenant_slot

logger = logging.getLogger(__name__)


async def _reconcile() -> int:
    threshold = datetime.now(timezone.utc) - timedelta(
        seconds=settings.CELERY_TASK_STALE_TIMEOUT
    )
    released = 0
    async with SessionLocal() as session:
        repo = AsyncTaskRepository(session)
        stale = await repo.find_stale_processing(threshold)
        for t in stale:
            if t.type == TaskType.DOCUMENT_INDEXING.value and t.resource_id:
                doc = await session.get(KnowledgeDocument, UUID(t.resource_id))
                if doc is not None:
                    doc.status = "failed"
                    try:
                        await asyncio.to_thread(
                            release_tenant_slot, customer_id=str(doc.customer_id)
                        )
                        released += 1
                    except Exception:
                        logger.warning(
                            "Failed to release tenant slot for stale task %s",
                            t.id,
                            exc_info=True,
                        )
            await repo.mark_failed(
                t.id,
                TaskErrorCode.TASK_STUCK.value,
                "Задача зависла в processing (timeout)",
                t.stage,
            )
        await session.commit()
        if released:
            logger.info("Released %d tenant slots for stale tasks", released)
        return len(stale)


@shared_task(name="tasks.reconcile_stale_background_tasks")
def reconcile_stale_background_tasks() -> int:
    return asyncio.run(_reconcile())
