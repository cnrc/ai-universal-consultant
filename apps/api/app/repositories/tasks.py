from datetime import datetime, timezone
from typing import Any, List, Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskType
from app.models.tasks import BackgroundTask


class AsyncTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        task_id: str,
        type: TaskType,
        customer_id: UUID,
        resource_id: Optional[str] = None,
    ) -> BackgroundTask:
        task = BackgroundTask(
            id=task_id,
            type=type.value,
            customer_id=customer_id,
            resource_id=resource_id,
            status="pending",
            progress=0,
        )
        self._session.add(task)
        await self._session.flush()
        return task

    async def mark_started(self, task_id: str, stage: Optional[str] = None) -> None:
        await self._session.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == task_id)
            .values(
                status="processing", stage=stage, started_at=datetime.now(timezone.utc)
            )
        )
        await self._session.flush()

    async def update_progress(
        self, task_id: str, progress: int, stage: Optional[str] = None
    ) -> None:
        values: dict[str, Any] = {"progress": max(0, min(100, int(progress)))}
        if stage is not None:
            values["stage"] = stage
        await self._session.execute(
            update(BackgroundTask).where(BackgroundTask.id == task_id).values(**values)
        )
        await self._session.flush()

    async def mark_completed(self, task_id: str, stage: Optional[str] = None) -> None:
        values = {
            "status": "completed",
            "progress": 100,
            "finished_at": datetime.now(timezone.utc),
        }
        if stage is not None:
            values["stage"] = stage
        await self._session.execute(
            update(BackgroundTask).where(BackgroundTask.id == task_id).values(**values)
        )
        await self._session.flush()

    async def mark_failed(
        self,
        task_id: str,
        error_code: str,
        error_message: str,
        stage: Optional[str],
    ) -> None:
        values = {
            "status": "failed",
            "error_code": error_code,
            "error_message": error_message,
            "finished_at": datetime.now(timezone.utc),
        }
        if stage is not None:
            values["stage"] = stage
        await self._session.execute(
            update(BackgroundTask).where(BackgroundTask.id == task_id).values(**values)
        )
        await self._session.flush()

    async def get(self, task_id: str) -> Optional[BackgroundTask]:
        result = await self._session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )
        return result.scalar_one_or_none()

    async def latest_by_resource(
        self, resource_id: str, type: TaskType
    ) -> Optional[BackgroundTask]:
        result = await self._session.execute(
            select(BackgroundTask)
            .where(
                BackgroundTask.resource_id == resource_id,
                BackgroundTask.type == type.value,
            )
            .order_by(BackgroundTask.created_at.desc())
        )
        return result.scalars().first()

    async def list_by_customer(
        self,
        customer_id: UUID,
        type: Optional[TaskType] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[BackgroundTask]:
        stmt = select(BackgroundTask).where(BackgroundTask.customer_id == customer_id)
        if type is not None:
            stmt = stmt.where(BackgroundTask.type == type.value)
        if status is not None:
            stmt = stmt.where(BackgroundTask.status == status)
        stmt = stmt.order_by(BackgroundTask.created_at.desc()).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def mark_cancelled(self, task_id: str, stage: Optional[str] = None) -> None:
        values = {
            "status": "cancelled",
            "finished_at": datetime.now(timezone.utc),
        }
        if stage is not None:
            values["stage"] = stage
        await self._session.execute(
            update(BackgroundTask).where(BackgroundTask.id == task_id).values(**values)
        )
        await self._session.flush()

    async def find_stale_processing(self, before: datetime) -> List[BackgroundTask]:
        stmt = select(BackgroundTask).where(
            BackgroundTask.status == "processing",
            BackgroundTask.updated_at < before,
        )
        return list((await self._session.execute(stmt)).scalars().all())
