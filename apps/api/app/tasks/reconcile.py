import asyncio
from datetime import datetime, timedelta, timezone
import logging

from celery import shared_task

from app.core.config import settings
from app.core.enums import TaskErrorCode
from app.db.session import SessionLocal
from app.repositories.tasks import AsyncTaskRepository


logger = logging.getLogger(__name__)


async def _reconcile() -> int:
    threshold = datetime.now(timezone.utc) - timedelta(
        seconds=settings.CELERY_TASK_STALE_TIMEOUT
    )
    async with SessionLocal() as session:
        repo = AsyncTaskRepository(session)
        stale = await repo.find_stale_processing(threshold)
        for t in stale:
            await repo.mark_failed(
                t.id,
                TaskErrorCode.TASK_STUCK.value,
                "Задача зависла в processing (timeout)",
                t.stage,
            )
        await session.commit()
        return len(stale)


@shared_task(name="tasks.reconcile_stale_background_tasks")
def reconcile_stale_background_tasks() -> int:
    return asyncio.run(_reconcile())
