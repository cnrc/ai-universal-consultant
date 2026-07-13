from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import BaseModel, BaseModelNoUpdate


class TelegramBotConfig(BaseModel):
    __tablename__ = "telegram_bot_config"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False
    )
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("agent.id"), nullable=False)
    bot_token_encrypted: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    bot_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    webhook_secret_token: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "agent_id",
            name="uq_telegram_bot_config_customer_agent",
        ),
        Index("ix_telegram_bot_config_customer", "customer_id"),
        Index("ix_telegram_bot_config_agent", "agent_id"),
    )


class TelegramProcessedUpdate(BaseModelNoUpdate):
    __tablename__ = "telegram_processed_update"

    bot_id: Mapped[UUID] = mapped_column(
        ForeignKey("telegram_bot_config.id"), nullable=False
    )
    update_id: Mapped[int] = mapped_column(Integer, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "bot_id",
            "update_id",
            name="uq_telegram_processed_update",
        ),
    )
