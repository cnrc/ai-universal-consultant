from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.schemas.agent import AgentCreate, AgentUpdate, AgentResponse
from app.services.agent import AgentService
from app.services.telegram_connection import TelegramWebhookRemovalError
from app.models.phase2 import User

router = APIRouter(
    prefix="/agents",
    tags=["Agents"],
)


@router.get(
    "/",
    summary="Список агентов",
    description=(
        "Возвращает список агентов текущей организации. "
        "Admin может передать customer_id, чтобы получить агентов конкретной "
        "организации (например, для карточек на странице организаций)."
    ),
    response_model=list[AgentResponse],
    status_code=status.HTTP_200_OK,
)
async def list_agents(
    customer_id: UUID | None = Query(
        None,
        description="Только для admin: ID организации, агентов которой нужно получить.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.AGENTS_READ)),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> list[AgentResponse]:
    target_customer_id = effective_customer_id
    if customer_id is not None and customer_id != effective_customer_id:
        if current_user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admin can query agents of another organization",
            )
        target_customer_id = customer_id

    service = AgentService(db, target_customer_id)
    agents = await service.list()
    return [AgentResponse.model_validate(a) for a in agents]


@router.post(
    "/",
    summary="Создать агента",
    description="Создаёт нового агента в текущей организации.",
    response_model=AgentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_agent(
    data: AgentCreate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.AGENTS_MANAGE)),
) -> AgentResponse:
    service = AgentService(db, customer_id)
    agent = await service.create(data)
    return AgentResponse.model_validate(agent)


@router.get(
    "/{agent_id}",
    summary="Получить агента",
    description="Возвращает агента по ID (только из своей организации).",
    response_model=AgentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_agent(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.AGENTS_READ)),
) -> AgentResponse:
    service = AgentService(db, customer_id)
    agent = await service.get(agent_id)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    return AgentResponse.model_validate(agent)


@router.patch(
    "/{agent_id}",
    summary="Обновить агента",
    description="Обновляет данные агента. Проверяет принадлежность prompt_template и provider_config к тому же tenant.",
    response_model=AgentResponse,
    status_code=status.HTTP_200_OK,
)
async def update_agent(
    agent_id: UUID,
    data: AgentUpdate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.AGENTS_MANAGE)),
) -> AgentResponse:
    service = AgentService(db, customer_id)
    agent = await service.update(agent_id, data)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    return AgentResponse.model_validate(agent)


@router.delete(
    "/{agent_id}",
    summary="Удалить агента",
    description="Удаляет агента (только из своей организации).",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_agent(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.AGENTS_MANAGE)),
) -> None:
    service = AgentService(db, customer_id)
    try:
        deleted = await service.delete(agent_id)
    except TelegramWebhookRemovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
