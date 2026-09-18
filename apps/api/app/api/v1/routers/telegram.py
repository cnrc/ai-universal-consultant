import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_effective_customer_id,
    get_db,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User
from app.core.config import settings
from app.core.crypto import decrypt_value
from app.integrations.telegram.client import TelegramClient
from app.models.telegram import (
    TelegramBotConfig,
    TelegramProcessedUpdate,
)
from app.schemas.telegram import (
    TelegramUpdate,
    TelegramWebhookResponse,
)
from app.services.telegram import TelegramService


class TelegramSetupResponse(BaseModel):
    webhook_url: str
    secret_token: str


router = APIRouter(prefix="/telegram", tags=["Telegram"])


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
    result = await db.execute(
        select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
    )
    bot_config = result.scalar_one_or_none()
    if bot_config is None:
        return TelegramWebhookResponse(status="ignored")

    if not bot_config.webhook_secret_token or not secrets.compare_digest(
        bot_config.webhook_secret_token,
        x_telegram_bot_api_secret_token or "",
    ):
        raise HTTPException(status_code=403)

    if not bot_config.is_active:
        return TelegramWebhookResponse(status="ignored (bot disabled)")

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
            update_id=payload.update_id,
        )
        .on_conflict_do_nothing(index_elements=["bot_id", "update_id"])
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
    )

    await db.commit()

    return TelegramWebhookResponse(status="ok")


@router.post(
    "/setup-webhook/{bot_id}",
    summary="Зарегистрировать вебхук в Telegram",
    description="Устанавливает URL вебхука и секретный токен для Telegram-бота.",
)
async def setup_telegram_webhook(
    bot_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramSetupResponse:
    result = await db.execute(
        select(TelegramBotConfig).where(
            TelegramBotConfig.id == bot_id,
            TelegramBotConfig.customer_id == customer_id,
        )
    )
    bot_config = result.scalar_one_or_none()
    if bot_config is None:
        raise HTTPException(status_code=404)

    if not settings.TELEGRAM_WEBHOOK_BASE_URL:
        raise HTTPException(
            status_code=400,
            detail="TELEGRAM_WEBHOOK_BASE_URL is not configured",
        )

    if bot_config.webhook_secret_token is None:
        bot_config.webhook_secret_token = secrets.token_hex(32)

    webhook_url = (
        f"{settings.TELEGRAM_WEBHOOK_BASE_URL}" f"/api/v1/telegram/webhook/{bot_id}"
    )
    bot_token = decrypt_value(bot_config.bot_token_encrypted)
    client = TelegramClient(bot_token)
    try:
        ok = await client.set_webhook(
            url=webhook_url,
            secret_token=bot_config.webhook_secret_token,
        )
    finally:
        await client.close()

    if not ok:
        raise HTTPException(
            status_code=502,
            detail="Failed to register webhook with Telegram API",
        )

    await db.commit()
    await db.refresh(bot_config)

    return TelegramSetupResponse(
        webhook_url=webhook_url,
        secret_token=bot_config.webhook_secret_token,
    )
