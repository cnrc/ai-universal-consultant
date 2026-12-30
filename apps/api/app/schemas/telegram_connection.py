"""Схемы управления подключением Telegram-бота через админ-панель.

В ответах нет ни Bot Token, ни webhook secret — только masked state.
Bot Token принимается как ``SecretStr``: он не попадает в ``repr`` модели,
а формат проверяется в сервисе (а не в Pydantic), чтобы стандартный ответ
422 FastAPI не эхом возвращал введённый токен в поле ``input`` (дополнительно
глобальный обработчик RequestValidationError удаляет input/ctx).
"""

from datetime import datetime
from enum import StrEnum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr


class TelegramConnectionStatus(StrEnum):
    NOT_CONNECTED = "not_connected"
    ACTIVE = "active"
    WEBHOOK_ERROR = "webhook_error"
    LEGACY_UNVERIFIED = "legacy_unverified"
    PENDING = "pending"


class TelegramWebhookStatus(StrEnum):
    NOT_CONFIGURED = "not_configured"
    PENDING = "pending"
    CONFIGURED = "configured"
    ERROR = "error"
    LEGACY_UNVERIFIED = "legacy_unverified"


class TelegramTokenRequest(BaseModel):
    bot_token: SecretStr
    # Необязательный клиентский идентификатор операции подключения: позволяет
    # после timeout отличить подтверждение именно этой операции от реконнекта
    # того же бота другим администратором.
    operation_id: Optional[str] = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$"
    )


class TelegramBotInfoResponse(BaseModel):
    """Публичные данные бота из getMe."""

    bot_id: int
    username: Optional[str] = None
    first_name: str


class TelegramTokenCheckResponse(BaseModel):
    """Результат проверки токена (ничего не сохраняется)."""

    valid: bool = True
    bot: TelegramBotInfoResponse
    already_connected_to_this_agent: bool = False


class TelegramWebhookState(BaseModel):
    status: TelegramWebhookStatus = TelegramWebhookStatus.NOT_CONFIGURED
    configured_at: Optional[datetime] = None
    last_error: Optional[str] = None
    # Когда webhook последний раз подтверждался внешним вызовом Telegram
    # (setWebhook/getWebhookInfo). None у legacy-строк и после ошибки.
    # getWebhookInfo подтверждает только URL, а не secret_token.
    verified_at: Optional[datetime] = None
    verified: bool = False
    # Отдельное подтверждение того, что Telegram применил именно сохранённый
    # secret_token (успешный setWebhook). getWebhookInfo секрет не возвращает.
    signature_verified_at: Optional[datetime] = None
    signature_verified: bool = False
    # Есть ли незавершённое снятие webhook старого бота после замены.
    cleanup_pending: bool = False


class TelegramConnectionState(BaseModel):
    """Masked state подключения: безопасно отдаётся во frontend."""

    agent_id: UUID
    status: TelegramConnectionStatus = TelegramConnectionStatus.NOT_CONNECTED
    is_active: bool = False
    bot: Optional[TelegramBotInfoResponse] = None
    # «123456789:••••••••» — публичный id бота и скрытая часть токена.
    token_masked: Optional[str] = None
    verified_at: Optional[datetime] = None
    webhook: TelegramWebhookState = TelegramWebhookState()
    # Идентификатор последней подтверждённой операции подключения. None у
    # старых записей; заполняется из клиентского operation_id.
    connection_operation_id: Optional[str] = None
    # Незавершённое намерение подключения/замены (replace/reconnect), если есть.
    pending_operation: Optional[str] = None
    # Безопасный текст последней неуспешной операции (например, неудачной
    # замены: прежний бот при этом остался подключён).
    last_error: Optional[str] = None
