from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select

from app.core.crypto import decrypt_value
from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramClient
from app.models.telegram import TelegramBotConfig
from app.services.agent import AgentService
from app.services.chat import ChatService

logger = get_logger(__name__)


class TelegramService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def handle_webhook(
        self,
        bot_id: UUID,
        chat_id: int,
        text: str,
        from_id: int,
        from_name: str | None,
    ) -> None:
        stmt = select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
        result = await self._session.execute(stmt)
        bot_config = result.scalar_one_or_none()
        if bot_config is None:
            logger.error("telegram_bot_not_found", bot_id=str(bot_id))
            return
        if not bot_config.is_active:
            logger.warning("telegram_bot_disabled", bot_id=str(bot_id))
            return

        customer_id = bot_config.customer_id
        agent_id = bot_config.agent_id
        bot_token = decrypt_value(bot_config.bot_token_encrypted)

        chat_service = ChatService(self._session, customer_id)
        agent_service = AgentService(
            self._session, customer_id, chat_service=chat_service
        )

        lead_external_id = str(from_id)
        lead_name = from_name or str(from_id)
        platform = "telegram"

        try:
            response = await agent_service.reply_with_chat(
                agent_id=agent_id,
                message=text,
                lead_external_id=lead_external_id,
                platform=platform,
                lead_name=lead_name,
            )
        except Exception:
            logger.exception(
                "telegram_reply_error",
                bot_id=str(bot_id),
                chat_id=chat_id,
            )
            raise

        client = TelegramClient(bot_token)
        try:
            success = await client.send_message(
                chat_id=chat_id,
                text=response.answer,
            )
            if not success:
                logger.error(
                    "telegram_send_failed",
                    bot_id=str(bot_id),
                    chat_id=chat_id,
                )
        finally:
            await client.close()
