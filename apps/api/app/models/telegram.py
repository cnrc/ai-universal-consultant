from typing import Optional
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import BaseModel


class TelegramBotConfig(BaseModel):
    __tablename__ = "telegram_bot_config"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id"), nullable=False
    )
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("agent.id"), nullable=False)
    bot_token_encrypted: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    bot_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "agent_id",
            name="uq_telegram_bot_config_token",
        ),
        Index("ix_telegram_bot_config_customer", "customer_id"),
        Index("ix_telegram_bot_config_agent", "agent_id"),
    )
