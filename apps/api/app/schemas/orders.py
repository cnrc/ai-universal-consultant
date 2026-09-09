"""Схемы для работы с заказами, эскалациями и уведомлениями."""

from datetime import datetime
from typing import Optional, List
from uuid import UUID
from decimal import Decimal

from pydantic import BaseModel, Field, ConfigDict

from app.core.enums import ProcessingStatus


# Order Schemas
class OrderItemBase(BaseModel):
    item_type: str = Field(..., pattern="^(product|service)$")
    item_name: str = Field(..., max_length=255)
    sku: Optional[str] = Field(None, max_length=100)
    quantity: int = Field(..., gt=0)
    unit_price: Decimal = Field(..., ge=0)
    currency: str = Field(default="RUB", max_length=3)


class OrderItemCreate(OrderItemBase):
    product_id: Optional[UUID] = None
    service_id: Optional[UUID] = None
    total_price: Decimal = Field(..., ge=0)


class OrderItemResponse(OrderItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    product_id: Optional[UUID]
    service_id: Optional[UUID]
    total_price: Decimal
    created_at: datetime


class PreliminaryOrderBase(BaseModel):
    notes: Optional[str] = None


class PreliminaryOrderCreate(PreliminaryOrderBase):
    dialog_id: UUID
    lead_id: UUID
    agent_id: UUID
    items: List[OrderItemCreate]
    total_amount: Decimal = Field(..., ge=0)
    currency: str = Field(default="RUB", max_length=3)


class PreliminaryOrderUpdate(BaseModel):
    status: Optional[str] = Field(None, pattern="^(draft|confirmed|cancelled)$")
    notes: Optional[str] = None


class PreliminaryOrderResponse(PreliminaryOrderBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    dialog_id: UUID
    lead_id: UUID
    agent_id: UUID
    status: str
    total_amount: Decimal
    currency: str
    confirmed_at: Optional[datetime]
    confirmed_by_user_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemResponse] = []


class PreliminaryOrderListResponse(BaseModel):
    orders: List[PreliminaryOrderResponse]
    total: int
    skip: int
    limit: int


# Escalation Schemas
class EscalationEventBase(BaseModel):
    reason: Optional[str] = None


class EscalationEventCreate(EscalationEventBase):
    dialog_id: UUID
    lead_id: UUID
    agent_id: UUID


class EscalationEventUpdate(BaseModel):
    status: Optional[str] = Field(
        None, pattern="^(open|in_progress|resolved|cancelled)$"
    )
    resolution_notes: Optional[str] = None


class EscalationEventResponse(EscalationEventBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    dialog_id: UUID
    lead_id: UUID
    agent_id: UUID
    status: str
    resolved_at: Optional[datetime]
    resolved_by_user_id: Optional[UUID]
    resolution_notes: Optional[str]
    created_at: datetime
    updated_at: datetime


class EscalationEventListResponse(BaseModel):
    escalations: List[EscalationEventResponse]
    total: int
    skip: int
    limit: int


class ResolveEscalationRequest(BaseModel):
    resolution_notes: Optional[str] = None


# Notification Schemas
class NotificationTargetBase(BaseModel):
    notification_type: str = Field(..., pattern="^(email|telegram|webhook)$")
    target_value: str = Field(..., max_length=255)
    is_active: bool = True
    metadata: Optional[dict] = None


class NotificationTargetCreate(NotificationTargetBase):
    user_id: Optional[UUID] = None


class NotificationTargetUpdate(BaseModel):
    is_active: Optional[bool] = None
    metadata: Optional[dict] = None


class NotificationTargetResponse(NotificationTargetBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    user_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime


class NotificationLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    notification_target_id: Optional[UUID]
    escalation_event_id: Optional[UUID]
    preliminary_order_id: Optional[UUID]
    notification_type: str
    target_value: str
    subject: Optional[str]
    body: str
    status: ProcessingStatus
    sent_at: Optional[datetime]
    error_message: Optional[str]
    created_at: datetime


class ConfirmOrderRequest(BaseModel):
    pass


class OrderUpdateRequest(BaseModel):
    status: str = Field(..., pattern=r"^(draft|confirmed|cancelled)$")


class ConfirmOrderResponse(BaseModel):
    order: PreliminaryOrderResponse
    message: str = "Order confirmed successfully"
