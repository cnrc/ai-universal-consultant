from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db, get_effective_customer_id
from app.core.capabilities import Capability, role_has_capability
from app.core.error_messages import public_error_message
from app.core.enums import TaskStatus, TaskStage, TaskType
from app.models.tasks import BackgroundTask
from app.repositories.tasks import AsyncTaskRepository
from app.schemas.operations import OperationsOverview
from app.schemas.tasks import TaskStatusResponse
from app.services.operations import DEFAULT_RECENT_LIMIT, OperationsService

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _to_response(task: BackgroundTask) -> TaskStatusResponse:
    return TaskStatusResponse(
        task_id=task.id,
        type=TaskType(task.type),
        customer_id=task.customer_id,
        # Для price_import resource_id — URL файла (возможна подпись): не отдаём.
        resource_id=(
            task.resource_id if task.type == TaskType.DOCUMENT_INDEXING.value else None
        ),
        stage=TaskStage(task.stage) if task.stage else None,
        status=TaskStatus(task.status),
        progress=task.progress,
        error_code=task.error_code,
        error_message=public_error_message(task.error_code, task.error_message),
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
    )


@router.get("/overview", response_model=OperationsOverview)
async def get_operations_overview(
    recent_limit: int = Query(default=DEFAULT_RECENT_LIMIT, ge=1, le=100),
    customer_id: UUID = Depends(get_effective_customer_id),
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OperationsOverview:
    """Активные и недавно завершённые операции для центра фоновых задач.

    Один дешёвый запрос вместо опроса каждой задачи. Объявлен до
    ``/{task_id}``, иначе «overview» воспринимался бы как id задачи.
    Состав зависит от прав: документы — knowledge.read, импорт — pricing.read.
    """
    return await OperationsService(db).overview(
        customer_id,
        include_documents=role_has_capability(
            current_user.role, Capability.KNOWLEDGE_READ
        ),
        include_imports=role_has_capability(current_user.role, Capability.PRICING_READ),
        recent_limit=recent_limit,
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
