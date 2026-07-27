from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_value
from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramClient
from app.models.telegram import TelegramBotConfig
from app.services.agent import AgentService
from app.services.chat import ChatService
from app.services.escalation import EscalationService

logger = get_logger(__name__)


class TelegramService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def handle_webhook(
        self,
        bot_config: TelegramBotConfig,
        chat_id: int,
        text: str,
        from_id: int,
        from_name: str | None,
    ) -> None:
        if not bot_config.is_active:
            logger.warning(
                "telegram_bot_disabled",
                bot_id=str(bot_config.id),
            )
            return

        customer_id = bot_config.customer_id
        agent_id = bot_config.agent_id
        bot_token = decrypt_value(bot_config.bot_token_encrypted)

        chat_service = ChatService(self._session, customer_id)
        agent_service = AgentService(
            self._session, customer_id, chat_service=chat_service
        )

        lead_external_id = f"{from_id}:{chat_id}"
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
                bot_id=str(bot_config.id),
                chat_id=chat_id,
            )
            raise

        if getattr(response, "need_escalation", False):
            lead = await chat_service.get_lead_by_external_id(
                lead_external_id, platform
            )
            if lead:
                dialog = await chat_service.get_active_dialog(lead.id, agent_id)
                if dialog:
                    escalation_service = EscalationService(self._session, customer_id)
                    escalation = await escalation_service.create_escalation(
                        dialog_id=dialog.id,
                        lead_id=lead.id,
                        agent_id=agent_id,
                        reason=text[:200],
                    )
                    await escalation_service.commit()
                    escalation_service.schedule_notifications(escalation.id)
                    response.answer = "Переключаю вас на специалиста поддержки. Пожалуйста, подождите."

        client = TelegramClient(bot_token)
        try:
            success = await client.send_message(
                chat_id=chat_id,
                text=response.answer,
            )
            if not success:
                logger.error(
                    "telegram_send_failed",
                    bot_id=str(bot_config.id),
                    chat_id=chat_id,
                )
                raise RuntimeError(
                    f"Telegram send_message failed for bot {bot_config.id}, "
                    f"chat {chat_id}"
                )
        finally:
            await client.close()
