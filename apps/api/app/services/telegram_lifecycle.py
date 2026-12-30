"""Снятие webhook при удалении агента/организации.

Каскадное удаление строк в БД само по себе не может вызвать Telegram API,
поэтому сервисы удаления вызывают эти функции ПОД захваченными locks (агент,
бот, организация) и до удаления сущности. Если Telegram временно недоступен,
удаление не считается успешным: credentials сохраняются, операцию можно
повторить. Отозванный токен (invalid_token) считается уже недействующим.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramApiError
from app.models.telegram import TelegramBotConfig
from app.repositories.telegram import get_bot_config_global
from app.schemas.telegram_connection import TelegramWebhookStatus
from app.services.telegram_connection import (
    TelegramConnectionService,
    TelegramWebhookRemovalError,
    _int_bot_id,
    _truncate_error,
    build_webhook_url,
    config_active_bot_id,
    derive_bot_id_from_token,
    is_legacy_bot_config,
    safe_decrypt_token,
    webhook_delete_allowed,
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
    has_pending = bool(
        config.pending_bot_token_encrypted
        or config.pending_operation
        or _int_bot_id(config.pending_bot_telegram_id)
    )

    if active_token is None and pending_token is None and not has_pending:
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

    async def _unreadable(message: str) -> None:
        config.last_operation_error = message
        try:
            await session.commit()
        except Exception:  # noqa: BLE001
            await session.rollback()
        raise TelegramWebhookRemovalError(409, "token_unreadable", message)

    legacy = is_legacy_bot_config(config)
    if legacy:
        # Legacy-строка игнорируется; активный legacy-webhook снимаем
        # best-effort. Pending-новый бот (если миграция не завершена) требует
        # подтверждённого снятия, как обычное подключение.
        if has_pending and pending_token is None:
            await _unreadable(
                "Не удалось прочитать токен незавершённой замены, поэтому снятие "
                "webhook не подтверждено. Восстановите ключ шифрования или "
                "обратитесь к администратору."
            )
        if pending_token is not None:
            allowed, verify_error = await webhook_delete_allowed(
                session, config, pending_token
            )
            pending_error = verify_error
            if pending_error is None and allowed:
                pending_error = await TelegramConnectionService._call_delete_webhook(
                    pending_token
                )
            if pending_error is not None and pending_error.code != "invalid_token":
                config.last_operation_error = _truncate_error(
                    f"Не удалось снять webhook: {pending_error.user_message}"
                )
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001
                    await session.rollback()
                status = 502 if pending_error.temporary else 422
                raise TelegramWebhookRemovalError(
                    status, pending_error.code, pending_error.user_message
                )
        if active_token is not None and active_token != pending_token:
            allowed, verify_error = await webhook_delete_allowed(
                session, config, active_token
            )
            if verify_error is not None:
                logger.warning(
                    "telegram_legacy_delete_webhook_verify_failed",
                    bot_config_id=str(config.id),
                    code=verify_error.code,
                )
            elif not allowed:
                logger.info(
                    "telegram_legacy_delete_webhook_skipped_foreign",
                    bot_config_id=str(config.id),
                )
            else:
                active_error = await TelegramConnectionService._call_delete_webhook(
                    active_token
                )
                if active_error is not None and active_error.code != "invalid_token":
                    logger.warning(
                        "telegram_legacy_delete_webhook_best_effort_failed",
                        bot_config_id=str(config.id),
                        code=active_error.code,
                    )
        config.webhook_status = TelegramWebhookStatus.NOT_CONFIGURED.value
        config.webhook_configured_at = None
        config.webhook_verified_at = None
        config.webhook_secret_verified_at = None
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
        return

    if active_token is None and pending_token is None:
        await _unreadable(
            "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
            "не подтверждено. Замените токен или обратитесь к администратору."
        )

    if has_pending and pending_token is None:
        # Незавершённая замена могла уже установить webhook другого бота:
        # удаление конфигурации без подтверждённого снятия недопустимо.
        await _unreadable(
            "Не удалось прочитать токен незавершённой замены, поэтому снятие "
            "webhook не подтверждено. Восстановите ключ шифрования или "
            "обратитесь к администратору."
        )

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

    if not active_covered:
        # Активный токен нечитаем, pending отсутствует/другой бот — снятие не
        # подтверждено. Проверяем ДО удаления любого из webhook.
        await _unreadable(
            "Не удалось прочитать сохранённый токен, поэтому снятие webhook "
            "не подтверждено. Замените токен или обратитесь к администратору."
        )

    failed: Optional[TelegramApiError] = None
    for token, _bot_id in tokens:
        allowed, verify_error = await webhook_delete_allowed(session, config, token)
        if verify_error is not None:
            failed = verify_error
            break
        if not allowed:
            logger.info(
                "telegram_delete_webhook_skipped_foreign",
                bot_config_id=str(config.id),
            )
            continue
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

    config.webhook_status = TelegramWebhookStatus.NOT_CONFIGURED.value
    config.webhook_configured_at = None
    config.webhook_verified_at = None
    config.webhook_secret_verified_at = None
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


@dataclass(frozen=True)
class WebhookRestoreTarget:
    bot_config_id: UUID
    agent_id: UUID
    bot_telegram_id: Optional[int]
    token: str
    secret: str
    url: str
    encrypted_token: bytes = b""
    is_pending: bool = False
    pending_operation: Optional[str] = None
    pending_bot_telegram_id: Optional[int] = None
    pending_bot_username: Optional[str] = None
    pending_bot_first_name: Optional[str] = None
    pending_started_at: Optional[datetime] = None


def collect_webhook_restore_targets(
    configs: list[TelegramBotConfig],
) -> list[WebhookRestoreTarget]:
    """Снимок активных и pending webhook'ов до удаления в Telegram.

    Нужен, чтобы при ошибке финального commit удаления агента/организации
    восстановить рабочие webhook'и и pending-намерение, а не оставить
    подключение повреждённым.
    """
    targets: list[WebhookRestoreTarget] = []
    for config in configs:
        if getattr(config, "customer_id", None) is None:
            continue
        url = build_webhook_url(config.id)
        if not url:
            continue
        legacy = is_legacy_bot_config(config)
        active_token = safe_decrypt_token(config.bot_token_encrypted)
        if active_token and config.webhook_secret_token and not legacy:
            targets.append(
                WebhookRestoreTarget(
                    bot_config_id=config.id,
                    agent_id=config.agent_id,
                    bot_telegram_id=config_active_bot_id(config),
                    token=active_token,
                    secret=config.webhook_secret_token,
                    url=url,
                    encrypted_token=bytes(config.bot_token_encrypted or b""),
                )
            )
        pending_token = safe_decrypt_token(config.pending_bot_token_encrypted)
        if (
            pending_token
            and config.pending_webhook_secret_token
            and config.pending_operation
        ):
            targets.append(
                WebhookRestoreTarget(
                    bot_config_id=config.id,
                    agent_id=config.agent_id,
                    bot_telegram_id=_int_bot_id(config.pending_bot_telegram_id),
                    token=pending_token,
                    secret=config.pending_webhook_secret_token,
                    url=url,
                    encrypted_token=bytes(config.pending_bot_token_encrypted or b""),
                    is_pending=True,
                    pending_operation=config.pending_operation,
                    pending_bot_telegram_id=_int_bot_id(config.pending_bot_telegram_id),
                    pending_bot_username=config.pending_bot_username,
                    pending_bot_first_name=config.pending_bot_first_name,
                    pending_started_at=config.pending_started_at,
                )
            )
    return targets


async def _restore_pending_fields(
    session: AsyncSession,
    target: WebhookRestoreTarget,
    error: Optional[TelegramApiError],
) -> None:
    await session.rollback()
    config = await get_bot_config_global(session, target.bot_config_id)
    if config is None:
        return
    config.pending_bot_token_encrypted = target.encrypted_token
    config.pending_bot_telegram_id = target.pending_bot_telegram_id
    config.pending_bot_username = target.pending_bot_username
    config.pending_bot_first_name = target.pending_bot_first_name
    config.pending_webhook_secret_token = target.secret
    config.pending_operation = target.pending_operation
    config.pending_started_at = target.pending_started_at
    if error is not None:
        config.last_operation_error = _truncate_error(
            f"Не удалось восстановить pending webhook: {error.user_message}"
        )
        logger.error(
            "telegram_pending_webhook_restore_failed",
            bot_config_id=str(target.bot_config_id),
            code=error.code,
        )
    try:
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.error(
            "telegram_webhook_restore_commit_failed",
            bot_config_id=str(target.bot_config_id),
            error_type=type(exc).__name__,
        )


async def restore_webhooks_after_failed_delete(
    session: AsyncSession,
    targets: list[WebhookRestoreTarget],
    *,
    reason: str = "Удаление не выполнено: webhook восстановлен после ошибки сохранения.",
) -> int:
    """Best-effort восстановление webhook после отката удаления агента/орг.

    Вызывается после rollback неудавшейся транзакции удаления. Сначала
    проверяет, что конфигурация ещё существует в БД: при неоднозначном
    исходе commit (запись уже удалена, но клиент получил ошибку) webhook
    удалённой сущности не воскрешается.
    """
    restored = 0
    for target in targets:
        await session.rollback()
        existing = await get_bot_config_global(session, target.bot_config_id)
        if existing is None:
            continue
        error = await TelegramConnectionService._call_set_webhook(
            target.token, target.secret, target.url
        )
        if target.is_pending:
            await _restore_pending_fields(session, target, error)
            if error is None:
                restored += 1
            continue
        await session.rollback()
        config = await get_bot_config_global(session, target.bot_config_id)
        if config is None:
            continue
        now = datetime.now(timezone.utc)
        if error is None:
            config.webhook_status = TelegramWebhookStatus.CONFIGURED.value
            config.webhook_configured_at = config.webhook_configured_at or now
            config.webhook_verified_at = now
            config.webhook_secret_verified_at = now
            config.webhook_last_error = None
            config.last_operation_error = _truncate_error(reason)
            config.is_active = True
            restored += 1
        else:
            config.webhook_status = TelegramWebhookStatus.ERROR.value
            config.webhook_configured_at = None
            config.webhook_verified_at = None
            config.webhook_secret_verified_at = None
            config.webhook_last_error = _truncate_error(
                f"Не удалось восстановить webhook: {error.user_message}"
            )
            config.last_operation_error = config.webhook_last_error
            config.is_active = False
            logger.error(
                "telegram_webhook_restore_failed",
                bot_config_id=str(target.bot_config_id),
                code=error.code,
            )
        try:
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.error(
                "telegram_webhook_restore_commit_failed",
                bot_config_id=str(target.bot_config_id),
                error_type=type(exc).__name__,
            )
    return restored
