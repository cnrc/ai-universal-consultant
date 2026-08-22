from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, get_effective_customer_id
from app.core.enums import ProcessingStatus, TaskStage, TaskType
from app.models.tasks import BackgroundTask
from app.repositories.tasks import AsyncTaskRepository
from app.schemas.tasks import TaskStatusResponse

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _to_response(task: BackgroundTask) -> TaskStatusResponse:
    return TaskStatusResponse(
        task_id=task.id,
        type=TaskType(task.type),
        customer_id=task.customer_id,
        resource_id=task.resource_id,
        stage=TaskStage(task.stage) if task.stage else None,
        status=ProcessingStatus(task.status),
        progress=task.progress,
        error_code=task.error_code,
        error_message=task.error_message,
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
    )


@router.get("/{task_id}", response_model=TaskStatusResponse)
async def get_task_status(
    task_id: str,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
) -> TaskStatusResponse:
    task = await AsyncTaskRepository(db).get(task_id)
    if task is None or task.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Task not found")
    return _to_response(task)


@router.get("", response_model=list[TaskStatusResponse])
async def list_tasks(
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    type: Optional[TaskType] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[TaskStatusResponse]:
    rows = await AsyncTaskRepository(db).list_by_customer(
        customer_id, type=type, status=status, limit=limit
    )
    return [_to_response(t) for t in rows]
