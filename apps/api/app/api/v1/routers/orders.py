from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_current_customer_id,
    require_manager_or_admin,
)
from app.models.phase2 import User
from app.schemas.orders import (
    PreliminaryOrderResponse,
    PreliminaryOrderListResponse,
    EscalationEventResponse,
    EscalationEventListResponse,
    ConfirmOrderRequest,
    ConfirmOrderResponse,
    ResolveEscalationRequest,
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
    customer_id: UUID = Depends(get_current_customer_id),
    _: User = Depends(require_manager_or_admin),
) -> PreliminaryOrderListResponse:
    service = OrderService(db, customer_id)
    if status:
        orders = await service.list_orders_by_status(status, skip, limit)
        total = await service.count_orders_by_status(status)
    else:
        orders = []
        total = 0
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
    customer_id: UUID = Depends(get_current_customer_id),
    _: User = Depends(require_manager_or_admin),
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
    customer_id: UUID = Depends(get_current_customer_id),
    current_user: User = Depends(require_manager_or_admin),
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
    customer_id: UUID = Depends(get_current_customer_id),
    _: User = Depends(require_manager_or_admin),
) -> EscalationEventListResponse:
    service = EscalationService(db, customer_id)
    if status:
        escalations = await service.list_escalations_by_status(status, skip, limit)
        total = await service.count_escalations_by_status(status)
    else:
        escalations = []
        total = 0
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
    customer_id: UUID = Depends(get_current_customer_id),
    _: User = Depends(require_manager_or_admin),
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
    customer_id: UUID = Depends(get_current_customer_id),
    current_user: User = Depends(require_manager_or_admin),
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
