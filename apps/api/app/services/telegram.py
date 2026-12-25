from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from uuid import UUID

from app.core.crypto import decrypt_value
from app.core.enums import UserStatus
from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramClient
from app.models.telegram import TelegramBotConfig
from app.models.phase2 import User
from app.models.orders import NotificationTarget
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
        bot_token: str | None = None,
    ) -> None:
        if not bot_config.is_active and bot_config.webhook_status != "pending":
            logger.warning("telegram_bot_disabled", bot_id=str(bot_config.id))
            return

        customer_id = bot_config.customer_id
        agent_id = bot_config.agent_id
        if bot_token is None:
            try:
                bot_token = decrypt_value(bot_config.bot_token_encrypted)
            except Exception:  # noqa: BLE001 - не логируем шифртекст/детали
                logger.error("telegram_token_decrypt_failed", bot_id=str(bot_config.id))
                return

        chat_service = ChatService(self._session, customer_id)

        manager = await self._get_manager_by_telegram_user_id(from_id, customer_id)

        if manager:
            await self._handle_manager_response(
                chat_id=chat_id,
                text=text,
                manager=manager,
                chat_service=chat_service,
                customer_id=customer_id,
                bot_token=bot_token,
                agent_id=agent_id,
            )
            return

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
                "telegram_reply_error", bot_id=str(bot_config.id), chat_id=chat_id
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
                    await escalation_service.schedule_notifications(escalation.id)
                    response.answer = "Переключаю вас на специалиста поддержки. Пожалуйста, подождите."

        client = TelegramClient(bot_token)
        try:
            success = await client.send_message(
                chat_id=chat_id,
                text=response.answer,
            )
            if not success:
                logger.error(
                    "telegram_send_failed", bot_id=str(bot_config.id), chat_id=chat_id
                )
                raise RuntimeError(
                    f"Telegram send_message failed for bot {bot_config.id}, "
                    f"chat {chat_id}"
                )
        finally:
            await client.close()

    async def _get_manager_by_telegram_user_id(
        self, telegram_user_id: int, customer_id: UUID
    ):
        """Найти менеджера по telegram_user_id (from_id из вебхука)."""
        result = await self._session.execute(
            select(User).where(
                User.telegram_user_id == telegram_user_id,  # 👈 from_id
                User.customer_id == customer_id,
                User.role.in_(["manager", "admin"]),
                # Отключённый сотрудник не должен управлять эскалациями
                # через бота, даже если его Telegram уже привязан.
                User.status == UserStatus.ACTIVE.value,
            )
        )
        manager = result.scalar_one_or_none()

        if manager:
            target_result = await self._session.execute(
                select(NotificationTarget).where(
                    NotificationTarget.customer_id == customer_id,
                    NotificationTarget.user_id == manager.id,
                    NotificationTarget.notification_type == "telegram",
                )
            )
            target = target_result.scalar_one_or_none()

            if not target:
                target = NotificationTarget(
                    customer_id=customer_id,
                    user_id=manager.id,
                    notification_type="telegram",
                    target_value=str(telegram_user_id),
                    is_active=True,
                )
                self._session.add(target)
                await self._session.flush()
                logger.info(
                    f" Auto-created NotificationTarget for manager {manager.email}"
                )

        return manager

    async def _handle_manager_response(
        self,
        chat_id: int,
        text: str,
        manager: User,
        chat_service: ChatService,
        customer_id: UUID,
        bot_token: str,
        agent_id: UUID | None = None,
    ):
        """Обработка ответа менеджера на эскалацию.

        Эскалация выбирается только среди эскалаций агента, чей бот получил
        сообщение менеджера: при нескольких ботах в организации нельзя
        ответить клиенту чужого агента или закрыть чужую эскалацию.
        """
        escalation_service = EscalationService(self._session, customer_id)

        escalations = await escalation_service.list_escalations(
            status="open", limit=1, agent_id=agent_id
        )
        if not escalations:
            await self._send_message(bot_token, chat_id, " Нет активных эскалаций.")
            return

        escalation = escalations[0]
        lead = await chat_service.get_lead(escalation.lead_id)
        if not lead:
            await self._send_message(bot_token, chat_id, " Клиент не найден.")
            return

        await chat_service.append_message(
            dialog_id=escalation.dialog_id,
            role="assistant",
            content=text,
            message_metadata={"manager_id": str(manager.id), "source": "telegram"},
        )

        if lead.platform == "telegram":
            try:
                client_chat_id = int(str(lead.external_id).split(":")[1])
            except (IndexError, ValueError):
                await self._send_message(
                    bot_token, chat_id, " Не удалось определить чат клиента."
                )
                return
            delivered = await self._send_message(
                bot_token,
                client_chat_id,
                f"👔 *Менеджер:*\n\n{text}",
            )
            if not delivered:
                await self._send_message(
                    bot_token,
                    chat_id,
                    " Не удалось отправить ответ клиенту. Эскалация осталась открытой.",
                )
                return

        await escalation_service.resolve_escalation(
            escalation_id=escalation.id,
            user_id=manager.id,
            notes=f"Ответ отправлен клиенту: {text[:100]}...",
        )

        dialog = await chat_service.get_dialog(escalation.dialog_id)
        if dialog:
            dialog.status = "active"
            await self._session.flush()

        await self._session.commit()
        await self._send_message(bot_token, chat_id, " Ответ отправлен клиенту.")

    async def _send_message(self, bot_token: str, chat_id: int, text: str) -> bool:
        """Отправить сообщение в Telegram; вернуть результат доставки."""
        client = TelegramClient(bot_token)
        try:
            return bool(await client.send_message(chat_id=chat_id, text=text))
        finally:
            await client.close()
