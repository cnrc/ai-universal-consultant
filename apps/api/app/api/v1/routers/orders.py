from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User
from app.schemas.orders import (
    PreliminaryOrderResponse,
    PreliminaryOrderListResponse,
    EscalationEventResponse,
    EscalationEventListResponse,
    ConfirmOrderRequest,
    ConfirmOrderResponse,
    ResolveEscalationRequest,
    OrderUpdateRequest,
)
from app.services.orders import OrderService
from app.services.escalation import EscalationService

orders_router = APIRouter(
    prefix="/orders",
    tags=["Orders"],
)

escalations_router = APIRouter(
    prefix="/escalations",
    tags=["Escalations"],
)


@orders_router.get(
    "/",
    summary="Список заказов",
    response_model=PreliminaryOrderListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_orders(
    status: Optional[str] = Query(None, pattern=r"^(draft|confirmed|cancelled)?$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.CHATS_READ)),
) -> PreliminaryOrderListResponse:
    service = OrderService(db, customer_id)
    orders = await service.list_orders(status, skip, limit)
    total = await service.count_orders(status)
    return PreliminaryOrderListResponse(
        orders=[PreliminaryOrderResponse.model_validate(o) for o in orders],
        total=total,
        skip=skip,
        limit=limit,
    )


@orders_router.get(
    "/{order_id}",
    summary="Получить заказ",
    response_model=PreliminaryOrderResponse,
    status_code=status.HTTP_200_OK,
)
async def get_order(
    order_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.CHATS_READ)),
) -> PreliminaryOrderResponse:
    service = OrderService(db, customer_id)
    order = await service.get_order(order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return PreliminaryOrderResponse.model_validate(order)


@orders_router.post(
    "/{order_id}/confirm",
    summary="Подтвердить заказ",
    response_model=ConfirmOrderResponse,
    status_code=status.HTTP_200_OK,
)
async def confirm_order(
    order_id: UUID,
    body: ConfirmOrderRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    current_user: User = Depends(require_capability(Capability.CHATS_REPLY)),
) -> ConfirmOrderResponse:
    service = OrderService(db, customer_id)
    order = await service.confirm_order(order_id, current_user.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    await service.commit()
    return ConfirmOrderResponse(
        order=PreliminaryOrderResponse.model_validate(order),
    )


@orders_router.patch(
    "/{order_id}",
    summary="Обновить статус заказа",
    description=(
        "Сейчас поддерживает только отмену (status=cancelled). Подтверждение "
        "заказа — через отдельный POST /{order_id}/confirm, а не через этот "
        "эндпоинт, чтобы не дублировать бизнес-логику простановки "
        "confirmed_at/confirmed_by_user_id."
    ),
    response_model=PreliminaryOrderResponse,
    status_code=status.HTTP_200_OK,
)
async def update_order(
    order_id: UUID,
    body: OrderUpdateRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.CHATS_REPLY)),
) -> PreliminaryOrderResponse:
    if body.status != "cancelled":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Only status='cancelled' is supported via PATCH /orders/{id}. "
                "Use POST /orders/{id}/confirm to confirm an order."
            ),
        )
    service = OrderService(db, customer_id)
    order = await service.cancel_order(order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    await service.commit()
    return PreliminaryOrderResponse.model_validate(order)


@escalations_router.get(
    "/",
    summary="Список эскалаций",
    response_model=EscalationEventListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_escalations(
    status: Optional[str] = Query(
        None, pattern=r"^(open|in_progress|resolved|cancelled)?$"
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.CHATS_READ)),
) -> EscalationEventListResponse:
    service = EscalationService(db, customer_id)
    escalations = await service.list_escalations(status, skip, limit)
    total = await service.count_escalations(status)
    return EscalationEventListResponse(
        escalations=[EscalationEventResponse.model_validate(e) for e in escalations],
        total=total,
        skip=skip,
        limit=limit,
    )


@escalations_router.get(
    "/{escalation_id}",
    summary="Получить эскалацию",
    response_model=EscalationEventResponse,
    status_code=status.HTTP_200_OK,
)
async def get_escalation(
    escalation_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.CHATS_READ)),
) -> EscalationEventResponse:
    service = EscalationService(db, customer_id)
    escalation = await service.get_escalation(escalation_id)
    if escalation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Escalation not found",
        )
    return EscalationEventResponse.model_validate(escalation)


@escalations_router.post(
    "/{escalation_id}/resolve",
    summary="Закрыть эскалацию",
    response_model=EscalationEventResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_escalation(
    escalation_id: UUID,
    body: ResolveEscalationRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    current_user: User = Depends(require_capability(Capability.CHATS_REPLY)),
) -> EscalationEventResponse:
    service = EscalationService(db, customer_id)
    escalation = await service.resolve_escalation(
        escalation_id, current_user.id, body.resolution_notes
    )
    if escalation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Escalation not found",
        )
    await service.commit()
    return EscalationEventResponse.model_validate(escalation)
