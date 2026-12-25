"""Снятие webhook при удалении агента/организации.

Каскадное удаление строк в БД само по себе не может вызвать Telegram API,
поэтому сервисы удаления вызывают эти функции ПОД захваченными locks (агент,
бот, организация) и до удаления сущности. Если Telegram временно недоступен,
удаление не считается успешным: credentials сохраняются, операцию можно
повторить. Отозванный токен (invalid_token) считается уже недействующим.
"""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramApiError
from app.models.telegram import TelegramBotConfig
from app.schemas.telegram_connection import TelegramWebhookStatus
from app.services.telegram_connection import (
    TelegramConnectionService,
    TelegramWebhookRemovalError,
    _int_bot_id,
    _truncate_error,
    config_active_bot_id,
    derive_bot_id_from_token,
    safe_decrypt_token,
)

logger = get_logger(__name__)

_MARK_SKIPPED = "webhook_removal_skipped_unreadable_token"


async def cleanup_single_config_webhook(
    session: AsyncSession, config: TelegramBotConfig
) -> None:
    """Снять webhook конфигурации (активный и pending токены).

    Вызывается под locks. При успехе/отозванном токене обновляет состояние
    конфигурации и коммитит; при временной ошибке сохраняет безопасный текст
    ошибки и бросает TelegramWebhookRemovalError, не удаляя credentials.
    """
    active_token: Optional[str] = safe_decrypt_token(config.bot_token_encrypted)
    pending_token: Optional[str] = safe_decrypt_token(
        config.pending_bot_token_encrypted
    )
    active_bot = config_active_bot_id(config)
    pending_bot = _int_bot_id(config.pending_bot_telegram_id) or (
        derive_bot_id_from_token(pending_token) if pending_token else None
    )

    if active_token is None and pending_token is None:
        # Строки, созданные в обход сервиса (например, старые тестовые/seed
        # данные), могли вообще не иметь настроенного webhook. Если нет ни
        # секрета, ни подтверждённого/legacy-статуса — снимать нечего.
        if (
            config.webhook_secret_token is None
            and config.webhook_status == TelegramWebhookStatus.NOT_CONFIGURED.value
        ):
            logger.warning(
                _MARK_SKIPPED,
                bot_config_id=str(config.id),
                reason="no_webhook_evidence",
            )
            return
        message = (
            "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
            "не подтверждено. Замените токен или обратитесь к администратору."
        )
        config.last_operation_error = message
        try:
            await session.commit()
        except Exception:  # noqa: BLE001
            await session.rollback()
        raise TelegramWebhookRemovalError(409, "token_unreadable", message)

    tokens: list[tuple[str, Optional[int]]] = []
    seen_tokens: set[str] = set()
    if active_token is not None:
        tokens.append((active_token, active_bot))
        seen_tokens.add(active_token)
    if pending_token is not None and pending_token not in seen_tokens:
        tokens.append((pending_token, pending_bot))
        seen_tokens.add(pending_token)

    active_covered = active_token is not None
    if active_token is None and pending_token is not None:
        # Тот же реальный бот, что и активный: снятие pending-токеном снимает
        # единственный webhook этого бота.
        stored_active_id = _int_bot_id(config.bot_telegram_id)
        active_covered = (
            stored_active_id is not None
            and pending_bot is not None
            and stored_active_id == pending_bot
        )

    failed: Optional[TelegramApiError] = None
    for token, _bot_id in tokens:
        error = await TelegramConnectionService._call_delete_webhook(token)
        if error is None or error.code == "invalid_token":
            continue
        failed = error
        break

    if failed is not None:
        config.last_operation_error = _truncate_error(
            f"Не удалось снять webhook: {failed.user_message}"
        )
        try:
            await session.commit()
        except Exception:  # noqa: BLE001
            await session.rollback()
        status = 502 if failed.temporary else 422
        raise TelegramWebhookRemovalError(status, failed.code, failed.user_message)

    if not active_covered:
        # Активный токен нечитаем, pending отсутствует/другой бот — снятие не
        # подтверждено. Если webhook никогда не настраивался, это уже
        # обработано выше; здесь остаётся только подтверждённый legacy.
        message = (
            "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
            "не подтверждено. Замените токен или обратитесь к администратору."
        )
        config.last_operation_error = message
        try:
            await session.commit()
        except Exception:  # noqa: BLE001
            await session.rollback()
        raise TelegramWebhookRemovalError(409, "token_unreadable", message)

    config.webhook_status = TelegramWebhookStatus.NOT_CONFIGURED.value
    config.webhook_configured_at = None
    config.webhook_verified_at = None
    config.webhook_last_error = None
    config.last_operation_error = None
    config.is_active = False
    TelegramConnectionService._clear_pending_fields(config)
    try:
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.error(
            "telegram_lifecycle_commit_failed",
            bot_config_id=str(config.id),
            error_type=type(exc).__name__,
        )
        raise TelegramWebhookRemovalError(
            503,
            "storage_error",
            "Не удалось сохранить состояние подключения. Повторите попытку.",
        ) from None


async def remove_webhooks_for_agent(
    session: AsyncSession,
    customer_id: UUID,
    agent_id: UUID,
    config: Optional[TelegramBotConfig],
) -> None:
    """Удалить webhook агента. Вызывается под locks из AgentService.delete."""
    if config is None or config.customer_id != customer_id:
        return
    await cleanup_single_config_webhook(session, config)
