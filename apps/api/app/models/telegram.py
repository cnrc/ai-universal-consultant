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
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.encrypted_column import EncryptedString
from app.db.base import BaseModel, BaseModelNoUpdate


class TelegramBotConfig(BaseModel):
    """Подключение Telegram-бота к агенту.

    В строке хранится только одно активное подключение (один агент — один
    бот). Замена бота выполняется в два этапа: новые credentials сначала
    складываются в ``pending_*`` и фиксируются в БД (durable intent), затем
    вызывается Telegram ``setWebhook`` и только после успеха pending
    становится активным. Старое рабочее подключение остаётся нетронутым,
    пока новый webhook не подтверждён.

    webhook_status:
      * ``not_configured`` — webhook не настроен;
      * ``pending`` — настройка начата/подтверждение не завершено;
      * ``configured`` — webhook подтверждён Telegram (setWebhook/getWebhookInfo);
      * ``error`` — последняя настройка/проверка завершилась ошибкой;
      * ``legacy_unverified`` — строка из старой установки (.env/seed),
        credentials и webhook сохранены, но состояние webhook не проверялось.
    """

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
        EncryptedString(), nullable=True
    )

    # --- Публичное состояние подключения --------------------------------
    bot_telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    bot_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    bot_first_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Идентификатор последней подтверждённой операции подключения (генерирует
    # клиент). Позволяет отличить переподключение того же бота разными
    # администраторами после timeout.
    connection_operation_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    pending_connection_operation_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    # not_configured | pending | configured | error | legacy_unverified
    webhook_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="not_configured",
        server_default="not_configured",
    )
    webhook_configured_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Время последней ВНЕШНЕЙ проверки/подтверждения webhook (setWebhook или
    # getWebhookInfo). Отделено от webhook_status: последний известный статус
    # может быть устаревшим, verified_at показывает, когда он подтверждался.
    webhook_verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Когда именно текущий webhook вместе с секретом был применён setWebhook.
    # getWebhookInfo подтверждает только URL и не возвращает secret_token,
    # поэтому это отдельное, более узкое подтверждение.
    webhook_secret_verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Безопасный (без токена/URL) текст последней ошибки настройки webhook.
    webhook_last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Безопасный текст последней ошибки операции (замена/отключение/проверка).
    last_operation_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)

    # --- Durable intent для замены/переподключения бота -----------------
    # Активные поля выше не меняются, пока новый setWebhook не подтверждён.
    pending_bot_token_encrypted: Mapped[Optional[bytes]] = mapped_column(
        BYTEA, nullable=True
    )
    pending_bot_telegram_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )
    pending_bot_username: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    pending_bot_first_name: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    pending_webhook_secret_token: Mapped[Optional[str]] = mapped_column(
        EncryptedString(), nullable=True
    )
    # replace (другой бот) | reconnect (тот же бот, новый токен)
    pending_operation: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    pending_started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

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
        # Legacy-строки с неразрешённой идентичностью (NULL) не блокируют
        # индекс; их уникальность обеспечивает recovery/проверка сервиса.
        Index(
            "uq_telegram_bot_config_bot_telegram_id",
            "bot_telegram_id",
            unique=True,
            postgresql_where=text(
                "bot_telegram_id IS NOT NULL "
                "AND webhook_status <> 'legacy_unverified'"
            ),
        ),
        Index(
            "uq_telegram_bot_config_pending_bot_telegram_id",
            "pending_bot_telegram_id",
            unique=True,
            postgresql_where=text("pending_bot_telegram_id IS NOT NULL"),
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
    # Реальный Telegram id бота. Дедупликация идёт по (telegram_bot_id,
    # update_id), а не по внутреннему UUID конфигурации: при замене бота
    # UUID сохраняется, а update_id нового бота может совпасть со старым.
    # Для legacy-строк, обработанных до миграции, значение может быть NULL.
    telegram_bot_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    update_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # processing | pending_delivery | delivering | delivered | failed.
    # 200 Telegram подтверждается только после фактической доставки ответа,
    # а при сбое отправки ответ сохраняется для повторной доставки без
    # повторного выполнения агента и дублирования заказов/эскалаций.
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="delivered", server_default="delivered"
    )
    response_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chat_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    # client | manager. Для manager-плана хранятся параметры доставки, чтобы
    # повторная обработка того же update не выбирала другую эскалацию/менеджера.
    delivery_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="client", server_default="client"
    )
    client_chat_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    manager_escalation_id: Mapped[Optional[UUID]] = mapped_column(Uuid, nullable=True)
    manager_dialog_id: Mapped[Optional[UUID]] = mapped_column(Uuid, nullable=True)
    manager_user_id: Mapped[Optional[UUID]] = mapped_column(Uuid, nullable=True)
    # Fencing-токен текущего захвата: устаревшая обработка не может
    # перезаписать состояние строки, перехваченной другой попыткой.
    claim_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    delivery_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "telegram_bot_id",
            "update_id",
            name="uq_telegram_processed_update_telegram_bot_update",
        ),
        # Индекс по bot_id нужен для FK и каскадного удаления при удалении
        # конфигурации/агента/организации (старая уникальность с ведущим
        # bot_id снята в 0026).
        Index("ix_telegram_processed_update_bot_id", "bot_id"),
    )


class TelegramWebhookRemoval(BaseModel):
    """Durable задание на снятие webhook старого/заменённого бота.

    Создаётся, когда Telegram временно недоступен при удалении webhook
    (например, после замены бота на другого). Токен хранится зашифрованным и
    никогда не логируется. Нет FK на telegram_bot_config: задание должно
    пережить удаление агента/организации.
    """

    __tablename__ = "telegram_webhook_removal"

    customer_id: Mapped[UUID] = mapped_column(nullable=False)
    source_config_id: Mapped[Optional[UUID]] = mapped_column(nullable=True)
    bot_telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    bot_token_encrypted: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Следующая попытка (backoff), чтобы неисправимые задания не занимали
    # начало очереди и не блокировали обработку остальных.
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_telegram_webhook_removal_bot", "bot_telegram_id"),
        Index("ix_telegram_webhook_removal_source_config", "source_config_id"),
        Index("ix_telegram_webhook_removal_next_attempt", "next_attempt_at"),
    )


class TelegramManagerEscalationSelection(BaseModel):
    """Выбранная менеджером эскалация для ответа через конкретного бота.

    Менеджер нажимает inline-кнопку в уведомлении об эскалации; следующий
    текстовый ответ в этом чате с этим ботом отправляется выбранному клиенту.
    """

    __tablename__ = "telegram_manager_escalation_selection"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"), nullable=False
    )
    bot_config_id: Mapped[UUID] = mapped_column(
        ForeignKey("telegram_bot_config.id", ondelete="CASCADE"), nullable=False
    )
    manager_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    escalation_id: Mapped[UUID] = mapped_column(
        ForeignKey("escalation_event.id", ondelete="CASCADE"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "bot_config_id",
            "manager_user_id",
            "chat_id",
            name="uq_telegram_manager_selection_actor",
        ),
        Index(
            "ix_telegram_manager_selection_customer",
            "customer_id",
        ),
        Index(
            "ix_telegram_manager_selection_escalation",
            "escalation_id",
        ),
    )
