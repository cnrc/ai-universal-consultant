"""Лёгкий агрегированный endpoint для главной страницы админ-панели."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_current_user,
    get_db,
    get_effective_customer_id,
)
from app.core.capabilities import Capability, role_has_capability
from app.models.chat import Dialog
from app.models.orders import PreliminaryOrder
from app.models.phase2 import Agent, ApiKey, KnowledgeDocument, User
from app.models.pricing import PriceItem
from app.schemas.dashboard import DashboardSummaryResponse

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Сводка для дашборда",
    description=(
        "Возвращает только агрегированные счётчики текущей организации: "
        "агенты, документы, прайс, API-ключи, чаты и заказы. Заменяет "
        "загрузку полных списков сущностей ради вычисления статистики."
    ),
)
async def get_dashboard_summary(
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    current_user: User = Depends(get_current_user),
) -> DashboardSummaryResponse:
    role = current_user.role
    total_agents = active_agents = None
    documents = pricing_items = api_keys = None
    total_chats = active_chats = escalation_chats = total_orders = None

    if role_has_capability(role, Capability.AGENTS_READ):
        result = await db.execute(
            select(
                func.count(Agent.id),
                func.count(Agent.id).filter(Agent.is_active.is_(True)),
            ).where(Agent.customer_id == customer_id)
        )
        total, active = result.one()
        total_agents = int(total)
        active_agents = int(active)

    if role_has_capability(role, Capability.KNOWLEDGE_READ):
        result = await db.execute(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.customer_id == customer_id
            )
        )
        documents = int(result.scalar_one())

    if role_has_capability(role, Capability.PRICING_READ):
        result = await db.execute(
            select(func.count(PriceItem.id)).where(
                PriceItem.customer_id == customer_id
            )
        )
        pricing_items = int(result.scalar_one())

    if role_has_capability(role, Capability.INTEGRATIONS_MANAGE):
        result = await db.execute(
            select(func.count(ApiKey.id)).where(ApiKey.customer_id == customer_id)
        )
        api_keys = int(result.scalar_one())

    if role_has_capability(role, Capability.CHATS_READ):
        result = await db.execute(
            select(
                func.count(Dialog.id),
                func.count(Dialog.id).filter(
                    Dialog.status.in_(("active", "open"))
                ),
                func.count(Dialog.id).filter(Dialog.status == "escalated"),
            ).where(Dialog.customer_id == customer_id)
        )
        total, active, escalated = result.one()
        total_chats = int(total)
        active_chats = int(active)
        escalation_chats = int(escalated)

        result = await db.execute(
            select(func.count(PreliminaryOrder.id)).where(
                PreliminaryOrder.customer_id == customer_id
            )
        )
        total_orders = int(result.scalar_one())

    return DashboardSummaryResponse(
        total_agents=total_agents,
        active_agents=active_agents,
        documents=documents,
        pricing_items=pricing_items,
        api_keys=api_keys,
        total_chats=total_chats,
        active_chats=active_chats,
        escalation_chats=escalation_chats,
        total_orders=total_orders,
    )
