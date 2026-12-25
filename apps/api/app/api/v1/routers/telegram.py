import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.core.logging import get_logger
from app.models.telegram import TelegramProcessedUpdate
from app.repositories.telegram import get_bot_config_global
from app.schemas.telegram import (
    TelegramUpdate,
    TelegramWebhookResponse,
)
from app.services.telegram import TelegramService
from app.services.telegram_connection import (
    derive_bot_id_from_token,
    safe_decrypt_token,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/telegram", tags=["Telegram"])


def _matches(secret: object, provided: str) -> bool:
    return (
        isinstance(secret, str)
        and bool(secret)
        and secrets.compare_digest(secret, provided)
    )


@router.post(
    "/webhook/{bot_id}",
    summary="Telegram webhook",
    description="Принимает входящие сообщения от Telegram Bot API. "
    "Бот определяется по bot_id из URL.",
    response_model=TelegramWebhookResponse,
    status_code=200,
)
async def telegram_webhook(
    bot_id: UUID,
    payload: TelegramUpdate,
    db: AsyncSession = Depends(get_db),
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> TelegramWebhookResponse:
    bot_config = await get_bot_config_global(db, bot_id)
    if bot_config is None:
        return TelegramWebhookResponse(status="ignored")

    provided_secret = x_telegram_bot_api_secret_token or ""
    active_match = _matches(bot_config.webhook_secret_token, provided_secret)
    pending_match = _matches(bot_config.pending_webhook_secret_token, provided_secret)
    if not active_match and not pending_match:
        raise HTTPException(status_code=403)

    pending_token = safe_decrypt_token(bot_config.pending_bot_token_encrypted)
    if pending_match and pending_token is None:
        # Pending-секрет совпал, но токен временно не читается: нельзя
        # подтверждать обработку через 200 (Telegram перестанет повторять).
        logger.warning("telegram_webhook_pending_token_unreadable", bot_id=str(bot_id))
        raise HTTPException(
            status_code=503, detail="Telegram webhook temporarily unavailable"
        )
    if pending_match and bot_config.pending_operation not in ("replace", "reconnect"):
        logger.warning("telegram_webhook_pending_state_invalid", bot_id=str(bot_id))
        raise HTTPException(
            status_code=503, detail="Telegram webhook temporarily unavailable"
        )
    use_pending = bool(
        pending_match
        and pending_token is not None
        and bot_config.pending_operation in ("replace", "reconnect")
    )

    if use_pending:
        effective_token = pending_token
        effective_bot_id = bot_config.pending_bot_telegram_id
    else:
        # Обычный (не pending) секрет: бот должен быть активен либо это
        # первичное подключение/настройка, чей setWebhook ещё подтверждается
        # (pending обрабатываем, чтобы не терять обновления при потере ответа).
        webhook_status = bot_config.webhook_status
        if not bot_config.is_active and webhook_status != "pending":
            if webhook_status == "legacy_unverified":
                # Старое намеренно неактивное подключение: сохраняем прежнее
                # поведение игнорирования.
                return TelegramWebhookResponse(status="ignored (bot disabled)")
            # Промежуточное/ошибочное состояние: не подтверждаем обработку
            # через 200, чтобы Telegram повторил доставку после восстановления.
            logger.warning(
                "telegram_webhook_inactive_intermediate_state",
                bot_id=str(bot_id),
                webhook_status=str(webhook_status),
            )
            raise HTTPException(
                status_code=503, detail="Telegram webhook temporarily unavailable"
            )
        effective_token = safe_decrypt_token(bot_config.bot_token_encrypted)
        effective_bot_id = bot_config.bot_telegram_id

    if effective_token is None:
        logger.warning("telegram_webhook_unreadable_token", bot_id=str(bot_id))
        raise HTTPException(
            status_code=503, detail="Telegram webhook temporarily unavailable"
        )

    if not isinstance(effective_bot_id, int) or isinstance(effective_bot_id, bool):
        effective_bot_id = derive_bot_id_from_token(effective_token)
    if effective_bot_id is None:
        logger.warning("telegram_webhook_unknown_bot_identity", bot_id=str(bot_id))
        raise HTTPException(
            status_code=503, detail="Telegram webhook temporarily unavailable"
        )

    if payload.message is None:
        return TelegramWebhookResponse(status="ignored (no message)")

    if payload.message.chat.type != "private":
        return TelegramWebhookResponse(status="ignored (non-private chat)")

    if payload.message.text is None or payload.message.from_field is None:
        return TelegramWebhookResponse(status="ignored (non-text)")

    msg = payload.message
    assert msg.text is not None
    assert msg.from_field is not None

    stmt = (
        pg_insert(TelegramProcessedUpdate)
        .values(
            bot_id=bot_id,
            telegram_bot_id=effective_bot_id,
            update_id=payload.update_id,
        )
        .on_conflict_do_nothing(index_elements=["telegram_bot_id", "update_id"])
    )
    result = await db.execute(stmt)
    if result.rowcount == 0:
        return TelegramWebhookResponse(status="ok")

    service = TelegramService(db)
    await service.handle_webhook(
        bot_config=bot_config,
        chat_id=msg.chat.id,
        text=msg.text,
        from_id=msg.from_field.id,
        from_name=msg.from_field.first_name,
        bot_token=effective_token,
    )

    await db.commit()

    return TelegramWebhookResponse(status="ok")
