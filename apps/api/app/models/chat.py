from typing import Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import BaseModel, BaseModelNoUpdate

_ALLOWED_ROLES = ("user", "assistant")


class Lead(BaseModelNoUpdate):
    __tablename__ = "lead"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "platform",
            "external_id",
            name="uq_lead_customer_platform_external_id",
        ),
        Index("ix_lead_customer_platform", "customer_id", "platform"),
    )


class Dialog(BaseModel):
    __tablename__ = "dialog"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent.id"), nullable=False, index=True
    )
    lead_id: Mapped[UUID] = mapped_column(
        ForeignKey("lead.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    platform: Mapped[str] = mapped_column(String(50), nullable=False)

    __table_args__ = (
        Index(
            "ix_dialog_customer_agent_lead_status",
            "customer_id",
            "agent_id",
            "lead_id",
            "status",
        ),
        Index("ix_dialog_customer_status", "customer_id", "status"),
    )


class DialogMessage(BaseModelNoUpdate):
    __tablename__ = "dialog_message"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dialog_id: Mapped[UUID] = mapped_column(
        ForeignKey("dialog.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_metadata: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_dialog_message_role",
        ),
        Index(
            "ix_dialog_message_customer_dialog",
            "customer_id",
            "dialog_id",
        ),
        Index(
            "ix_dialog_message_customer_dialog_created",
            "customer_id",
            "dialog_id",
            "created_at",
        ),
    )
