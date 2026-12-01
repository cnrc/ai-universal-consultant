from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import BaseModel, BaseModelNoUpdate


class TelegramBotConfig(BaseModel):
    __tablename__ = "telegram_bot_config"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent.id", ondelete="CASCADE"), nullable=False
    )

    # --- Секретные поля -------------------------------------------------
    # Никогда не попадают в Pydantic-схемы ответов: наружу отдаётся только
    # TelegramConnectionState (см. app.schemas.telegram_connection).
    bot_token_encrypted: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    webhook_secret_token: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )

    # --- Публичное состояние подключения --------------------------------
    bot_telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    bot_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    bot_first_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # not_configured | configured | error
    webhook_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="not_configured",
        server_default="not_configured",
    )
    webhook_configured_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Безопасный (без токена/URL) текст последней ошибки настройки webhook.
    webhook_last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "agent_id",
            name="uq_telegram_bot_config_customer_agent",
        ),
        Index("ix_telegram_bot_config_customer", "customer_id"),
        Index("ix_telegram_bot_config_agent", "agent_id"),
        # Один Telegram-бот может иметь только один webhook, поэтому его нельзя
        # подключить к двум агентам (в том числе разных организаций).
        Index(
            "uq_telegram_bot_config_bot_telegram_id",
            "bot_telegram_id",
            unique=True,
        ),
    )


class TelegramProcessedUpdate(BaseModelNoUpdate):
    __tablename__ = "telegram_processed_update"

    # Эта таблица — единственная в графе customer_account без собственного
    # customer_id: она достаёт до организации только через bot_id, поэтому
    # ondelete="CASCADE" здесь обязателен — иначе удаление organization
    # (которое каскадно удаляет telegram_bot_config через его customer_id)
    # упрётся в оставшиеся строки, ссылающиеся на уже удалённый bot.
    bot_id: Mapped[UUID] = mapped_column(
        ForeignKey("telegram_bot_config.id", ondelete="CASCADE"), nullable=False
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
