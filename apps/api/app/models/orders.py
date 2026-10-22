"""
Модели для обработки заявок: предварительные заказы, позиции, эскалация и уведомления.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    DateTime,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel, BaseModelNoUpdate


class PreliminaryOrder(BaseModel):
    """Предварительный заказ, созданный агентом на основе диалога."""

    __tablename__ = "preliminary_order"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dialog_id: Mapped[UUID] = mapped_column(
        ForeignKey("dialog.id"), nullable=False, index=True
    )
    lead_id: Mapped[UUID] = mapped_column(
        ForeignKey("lead.id"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", index=True
    )
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    confirmed_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("user.id"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'confirmed', 'cancelled')",
            name="ck_preliminary_order_status",
        ),
        Index(
            "ix_preliminary_order_customer_status",
            "customer_id",
            "status",
        ),
        Index(
            "ix_preliminary_order_customer_dialog",
            "customer_id",
            "dialog_id",
        ),
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )


class OrderItem(BaseModelNoUpdate):
    """Позиция заказа с фиксированной ценой на момент создания."""

    __tablename__ = "order_item"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("preliminary_order.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("product.id"), nullable=True
    )
    service_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("service.id"), nullable=True
    )
    item_type: Mapped[str] = mapped_column(String(20), nullable=False)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    quantity: Mapped[int] = mapped_column(nullable=False, default=1)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    total_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")

    __table_args__ = (
        CheckConstraint(
            "item_type IN ('product', 'service')",
            name="ck_order_item_type",
        ),
        CheckConstraint(
            "(item_type = 'product' AND product_id IS NOT NULL AND service_id IS NULL) OR "
            "(item_type = 'service' AND service_id IS NOT NULL AND product_id IS NULL)",
            name="ck_order_item_product_or_service",
        ),
        CheckConstraint(
            "quantity > 0",
            name="ck_order_item_quantity_positive",
        ),
        Index(
            "ix_order_item_customer_order",
            "customer_id",
            "order_id",
        ),
    )

    order: Mapped["PreliminaryOrder"] = relationship(back_populates="items")


class EscalationEvent(BaseModel):
    """Событие эскалации диалога на менеджера."""

    __tablename__ = "escalation_event"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dialog_id: Mapped[UUID] = mapped_column(
        ForeignKey("dialog.id"), nullable=False, index=True
    )
    lead_id: Mapped[UUID] = mapped_column(
        ForeignKey("lead.id"), nullable=False, index=True
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent.id"), nullable=False, index=True
    )
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", index=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("user.id"), nullable=True
    )
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved', 'cancelled')",
            name="ck_escalation_event_status",
        ),
        Index(
            "ix_escalation_event_customer_status",
            "customer_id",
            "status",
        ),
        Index(
            "ix_escalation_event_customer_dialog",
            "customer_id",
            "dialog_id",
        ),
    )


class NotificationTarget(BaseModel):
    """Цель для отправки уведомлений (email/telegram менеджера)."""

    __tablename__ = "notification_target"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("user.id"), nullable=True
    )
    notification_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_value: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    extra_metadata: Mapped[Optional[dict]] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "notification_type IN ('email', 'telegram', 'webhook')",
            name="ck_notification_target_type",
        ),
        UniqueConstraint(
            "customer_id",
            "notification_type",
            "target_value",
            name="uq_notification_target_customer_type_value",
        ),
        Index(
            "ix_notification_target_customer_active",
            "customer_id",
            "is_active",
        ),
    )


class NotificationLog(BaseModelNoUpdate):
    """Лог отправленных уведомлений."""

    __tablename__ = "notification_log"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    notification_target_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("notification_target.id"), nullable=True
    )
    escalation_event_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("escalation_event.id"), nullable=True
    )
    preliminary_order_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("preliminary_order.id"), nullable=True
    )
    notification_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_value: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    sent_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "notification_type IN ('email', 'telegram', 'webhook')",
            name="ck_notification_log_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed')",
            name="ck_notification_log_status",
        ),
        Index(
            "ix_notification_log_customer_status",
            "customer_id",
            "status",
        ),
        Index(
            "ix_notification_log_customer_escalation",
            "customer_id",
            "escalation_event_id",
        ),
    )
