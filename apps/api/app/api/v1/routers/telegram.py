from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.schemas.telegram import (
    TelegramUpdate,
    TelegramWebhookResponse,
)
from app.services.telegram import TelegramService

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
) -> TelegramWebhookResponse:
    if payload.message is None or payload.message.text is None:
        return TelegramWebhookResponse(status="ignored (non-text)")
    msg = payload.message
    if msg.from_field is None:
        return TelegramWebhookResponse(status="ignored (no sender)")
    assert msg.text is not None
    service = TelegramService(db)
    await service.handle_webhook(
        bot_id=bot_id,
        chat_id=msg.chat.id,
        text=msg.text,
        from_id=msg.from_field.id,
        from_name=msg.from_field.first_name,
    )

    return TelegramWebhookResponse(status="ok")
