import logging
from collections.abc import Sequence
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.db.session import SessionLocal
from app.models.tasks import BackgroundTask
from app.repositories.tasks import AsyncTaskRepository

logger = logging.getLogger(__name__)


class TaskTracker:
    def __init__(
        self,
        session: AsyncSession,
        task_id: str,
        type: TaskType,
        customer_id: UUID,
        resource_id: Optional[str] = None,
        mirror_ids: Sequence[str] = (),
    ) -> None:
        self._repo = AsyncTaskRepository(session)
        self._task_id = task_id
        self._type = type
        self._customer_id = customer_id
        self._resource_id = resource_id
        # Доп. id (например parent/root Celery id), которые обновляются вместе
        # с основной строкой: каждая stage-задача ведёт собственную строку
        # BackgroundTask (по своему Celery id) и агрегатную строку корня.
        self._mirror_ids = tuple(
            dict.fromkeys(mid for mid in mirror_ids if mid and mid != task_id)
        )

    def _ids(self) -> tuple[str, ...]:
        return (self._task_id, *self._mirror_ids)

    async def start(self, stage: Optional[TaskStage] = None) -> None:
        for task_id in self._ids():
            await self._repo.mark_started(task_id, _stage(stage))

    async def progress(self, percent: int, stage: Optional[TaskStage] = None) -> None:
        for task_id in self._ids():
            await self._repo.update_progress(task_id, percent, _stage(stage))

    async def complete(self, stage: Optional[TaskStage] = None) -> None:
        for task_id in self._ids():
            await self._repo.mark_completed(task_id, _stage(stage))

    async def fail(
        self, code: TaskErrorCode, message: str, stage: Optional[TaskStage] = None
    ) -> None:
        for task_id in self._ids():
            await self._repo.mark_failed(task_id, code.value, message, _stage(stage))

    async def cancelled(self, stage: Optional[TaskStage] = None) -> None:
        for task_id in self._ids():
            await self._repo.mark_cancelled(task_id, _stage(stage))

    async def ensure_created(self) -> None:
        for task_id in self._ids():
            if await self._repo.get(task_id) is None:
                await self._repo.create(
                    task_id, self._type, self._customer_id, self._resource_id
                )

    async def complete_if_active(self, stage: TaskStage | None = None) -> None:
        """Завершить только pending/processing строку (без зеркал).

        Терминальные строки (failed/cancelled/completed) не перезаписываются —
        используется для финализации child-строки собственной Celery-задачи
        после успешного завершения stage.
        """
        row = await self._repo.get(self._task_id)
        if row is None:
            row = await self._repo.create(
                self._task_id, self._type, self._customer_id, self._resource_id
            )
        if row.status in ("pending", "processing"):
            await self._repo.mark_completed(self._task_id, _stage(stage))


def _stage(stage: Optional[TaskStage]) -> Optional[str]:
    return stage.value if stage is not None else None


async def record_task_enqueued(
    task_id: str,
    type: TaskType,
    customer_id: UUID,
    resource_id: Optional[str] = None,
) -> Optional[BackgroundTask]:
    try:
        async with SessionLocal() as session:
            existing = await session.get(BackgroundTask, task_id)
            if existing is not None:
                return existing
            repo = AsyncTaskRepository(session)
            task = await repo.create(task_id, type, customer_id, resource_id)
            await session.commit()
            return task
    except Exception:
        logger.warning("record_task_enqueued failed for %s", task_id, exc_info=True)
        return None
