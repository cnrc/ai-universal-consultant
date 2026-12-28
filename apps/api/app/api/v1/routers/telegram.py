import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.core.logging import get_logger
from app.repositories.telegram import get_bot_config_global
from app.schemas.telegram import (
    TelegramUpdate,
    TelegramWebhookResponse,
)
from app.services.telegram import TelegramService
from app.services.telegram_connection import (
    derive_bot_id_from_token,
    is_legacy_bot_config,
    safe_decrypt_token,
)
from app.services.telegram_updates import (
    claim_telegram_update,
    mark_update_delivered,
    mark_update_failed,
    stage_update_reply_ready,
    store_manager_reply_plan,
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
    if is_legacy_bot_config(bot_config):
        # Legacy-боты полностью отключены до переподключения через админку.
        # Исключение — pending-секрет уже начатой миграции на нового бота.
        pending_match = _matches(
            bot_config.pending_webhook_secret_token, provided_secret
        )
        if pending_match and bot_config.pending_operation not in (
            "replace",
            "reconnect",
        ):
            pending_match = False
        if not pending_match:
            return TelegramWebhookResponse(
                status="ignored (legacy bot requires reconnection)"
            )
        active_match = False
    else:
        active_match = _matches(bot_config.webhook_secret_token, provided_secret)
        pending_match = _matches(
            bot_config.pending_webhook_secret_token, provided_secret
        )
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

    claim = await claim_telegram_update(
        db,
        bot_config_id=bot_id,
        telegram_bot_id=effective_bot_id,
        update_id=payload.update_id,
        chat_id=msg.chat.id,
    )
    if claim.action == "duplicate":
        return TelegramWebhookResponse(status="ok")
    if claim.action == "busy":
        # Этот update уже обрабатывается/доставляется другим запросом.
        # Нельзя подтверждать его 200: если та попытка упадёт, Telegram
        # должен повторить доставку.
        raise HTTPException(
            status_code=503, detail="Telegram webhook temporarily unavailable"
        )

    claim_token = claim.claim_token or ""

    # claim_telegram_update() мог выполнить rollback/commit, истекающий ORM-
    # атрибуты bot_config; перечитываем строку перед использованием.
    fresh_config = await get_bot_config_global(db, bot_id)
    if fresh_config is None:
        await mark_update_failed(db, claim.row_id, claim_token)
        return TelegramWebhookResponse(status="ignored")
    bot_config = fresh_config

    if claim.action == "redeliver":
        # Ответ/план уже сохранён до сбоя отправки: повторяем доставку без
        # повторного запуска агента и без повторного выбора эскалации.
        service = TelegramService(db)
        try:
            if (
                claim.delivery_kind == "manager"
                and claim.response_text is not None
                and claim.manager_escalation_id is not None
                and claim.manager_dialog_id is not None
                and claim.manager_user_id is not None
                and claim.client_chat_id is not None
            ):
                await service.complete_manager_reply_plan(
                    customer_id=bot_config.customer_id,
                    escalation_id=claim.manager_escalation_id,
                    dialog_id=claim.manager_dialog_id,
                    manager_id=claim.manager_user_id,
                    client_chat_id=claim.client_chat_id,
                    manager_chat_id=(
                        claim.chat_id if claim.chat_id is not None else msg.chat.id
                    ),
                    client_message=claim.response_text,
                    bot_token=effective_token,
                )
            else:
                target_chat_id = (
                    claim.client_chat_id
                    if claim.client_chat_id is not None
                    else (claim.chat_id if claim.chat_id is not None else msg.chat.id)
                )
                await service.deliver_stored_reply(
                    bot_config=bot_config,
                    chat_id=target_chat_id,
                    text=claim.response_text or "",
                    bot_token=effective_token,
                )
        except Exception:
            await mark_update_failed(db, claim.row_id, claim_token)
            raise
        await mark_update_delivered(db, claim.row_id, claim_token)
        return TelegramWebhookResponse(status="ok")

    async def _on_reply_ready(answer: str) -> None:
        # Вызывается из reply_with_chat до общего commit: состояние доставки
        # и бизнес-данные фиксируются одной транзакцией.
        lease_ok = await stage_update_reply_ready(db, claim.row_id, claim_token, answer)
        if not lease_ok:
            raise RuntimeError("telegram_update_lease_lost")

    async def _on_manager_plan(
        message_text: str,
        client_chat_id: int,
        escalation_id: UUID,
        dialog_id: UUID,
        manager_id: UUID,
    ) -> bool:
        return await store_manager_reply_plan(
            db,
            claim.row_id,
            claim_token,
            message_text=message_text,
            client_chat_id=client_chat_id,
            escalation_id=escalation_id,
            dialog_id=dialog_id,
            manager_id=manager_id,
        )

    service = TelegramService(
        db,
        on_reply_ready=_on_reply_ready,
        on_manager_plan=_on_manager_plan,
    )
    try:
        await service.handle_webhook(
            bot_config=bot_config,
            chat_id=msg.chat.id,
            text=msg.text,
            from_id=msg.from_field.id,
            from_name=msg.from_field.first_name,
            bot_token=effective_token,
        )
    except Exception as exc:
        answer = getattr(exc, "answer", None)
        await mark_update_failed(
            db,
            claim.row_id,
            claim_token,
            response_text=answer if isinstance(answer, str) else None,
        )
        raise

    # 200 OK выставляется только после успешной доставки ответа.
    await mark_update_delivered(db, claim.row_id, claim_token)
    return TelegramWebhookResponse(status="ok")
