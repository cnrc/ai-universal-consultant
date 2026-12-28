from collections.abc import Awaitable, Callable
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.crypto import decrypt_value
from app.core.enums import UserStatus
from app.core.logging import get_logger
from app.integrations.telegram.client import TelegramClient
from app.models.telegram import TelegramBotConfig
from app.models.phase2 import User
from app.models.orders import EscalationEvent, NotificationTarget
from app.schemas.agent import AgentReplyResponse
from app.services.agent import AgentService
from app.services.chat import ChatService
from app.services.escalation import EscalationService
from app.services.telegram_connection import is_legacy_bot_config

logger = get_logger(__name__)

_MANAGER_REPLY_PREFIX = "👔 *Менеджер:*\n\n"
_ESCALATION_HANDOFF_ANSWER = (
    "Переключаю вас на специалиста поддержки. Пожалуйста, подождите."
)


class TelegramDeliveryError(RuntimeError):
    """Ответ сформирован, но не доставлен в Telegram.

    ``answer`` позволяет сохранить текст ответа для повторной доставки по
    тому же update_id без повторного запуска агента.
    """

    def __init__(self, message: str, *, answer: Optional[str] = None) -> None:
        super().__init__(message)
        self.answer = answer


class TelegramService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        on_reply_ready: Optional[Callable[[str], Awaitable[None]]] = None,
        on_manager_plan: Optional[
            Callable[[str, int, UUID, UUID, UUID], Awaitable[bool]]
        ] = None,
    ) -> None:
        self._session = session
        self._on_reply_ready = on_reply_ready
        self._on_manager_plan = on_manager_plan

    async def _prepare_answer_before_commit(self, response: AgentReplyResponse) -> None:
        if response.need_escalation:
            response.answer = _ESCALATION_HANDOFF_ANSWER
        if self._on_reply_ready is not None:
            await self._on_reply_ready(response.answer)

    async def handle_webhook(
        self,
        bot_config: TelegramBotConfig,
        chat_id: int,
        text: str,
        from_id: int,
        from_name: str | None,
        bot_token: str | None = None,
    ) -> None:
        if is_legacy_bot_config(bot_config) and not bot_config.pending_operation:
            logger.warning("telegram_legacy_bot_ignored", bot_id=str(bot_config.id))
            return
        if not bot_config.is_active and bot_config.webhook_status != "pending":
            logger.warning("telegram_bot_disabled", bot_id=str(bot_config.id))
            return

        customer_id = bot_config.customer_id
        agent_id = bot_config.agent_id
        if bot_token is None:
            try:
                bot_token = decrypt_value(bot_config.bot_token_encrypted)
            except Exception as exc:  # noqa: BLE001 - не логируем шифртекст/детали
                logger.error("telegram_token_decrypt_failed", bot_id=str(bot_config.id))
                raise RuntimeError("telegram_token_unreadable") from exc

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
            self._session,
            customer_id,
            chat_service=chat_service,
            before_commit_answer=self._prepare_answer_before_commit,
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

        await self._deliver_reply_or_raise(
            bot_config=bot_config,
            chat_id=chat_id,
            text=response.answer,
            bot_token=bot_token,
        )

    async def deliver_stored_reply(
        self,
        *,
        bot_config: TelegramBotConfig,
        chat_id: int,
        text: str,
        bot_token: str,
    ) -> None:
        """Повторно отправить ранее сохранённый ответ (ретрансляция Telegram)."""
        await self._deliver_reply_or_raise(
            bot_config=bot_config,
            chat_id=chat_id,
            text=text,
            bot_token=bot_token,
        )

    async def _deliver_reply_or_raise(
        self,
        *,
        bot_config: TelegramBotConfig,
        chat_id: int,
        text: str,
        bot_token: str,
    ) -> None:
        # Для клиентского ответа состояние pending_delivery уже зафиксировано
        # атомарно вместе с бизнес-данными в reply_with_chat().
        client = TelegramClient(bot_token)
        try:
            success = await client.send_message(chat_id=chat_id, text=text)
        finally:
            await client.close()
        if not success:
            logger.error(
                "telegram_send_failed", bot_id=str(bot_config.id), chat_id=chat_id
            )
            raise TelegramDeliveryError(
                f"Telegram send_message failed for bot {bot_config.id}, "
                f"chat {chat_id}",
                answer=text,
            )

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
        use_plan = self._on_manager_plan is not None

        escalations = await escalation_service.list_escalations(
            status="open",
            limit=1,
            agent_id=agent_id,
            for_update=not use_plan,
        )
        if not escalations:
            await self._send_message(bot_token, chat_id, " Нет активных эскалаций.")
            return

        escalation = escalations[0]
        lead = await chat_service.get_lead(escalation.lead_id)
        if not lead:
            await self._send_message(bot_token, chat_id, " Клиент не найден.")
            return

        if lead.platform != "telegram":
            # Ответ через Telegram возможен только Telegram-клиенту. Нельзя
            # закрывать обращение другого канала и добавлять в его историю
            # сообщение, которое клиент не получал.
            await self._send_message(
                bot_token,
                chat_id,
                " Ответ не доставлен: клиент обратился через другой канал, "
                "отправка через Telegram невозможна. Эскалация осталась открытой.",
            )
            return

        try:
            client_chat_id = int(str(lead.external_id).split(":")[1])
        except (IndexError, ValueError):
            await self._send_message(
                bot_token, chat_id, " Не удалось определить чат клиента."
            )
            return
        client_message = f"{_MANAGER_REPLY_PREFIX}{text}"

        if use_plan:
            assert self._on_manager_plan is not None
            plan_saved = await self._on_manager_plan(
                client_message,
                client_chat_id,
                escalation.id,
                escalation.dialog_id,
                manager.id,
            )
            if not plan_saved:
                raise RuntimeError("telegram_update_lease_lost")
            # Сохранение плана коммитит сессию и отпускает прежний row lock;
            # заново блокируем эскалацию, чтобы два ответа менеджеров не шли
            # одновременно. Если её уже закрыли — не отправляем ответ.
            locked = await self._get_open_escalation_for_update(
                escalation.id, customer_id
            )
            if locked is None:
                await self._send_message(bot_token, chat_id, " Нет активных эскалаций.")
                return
            escalation = locked

        await self._deliver_manager_reply(
            escalation=escalation,
            escalation_service=escalation_service,
            chat_service=chat_service,
            manager_id=manager.id,
            client_chat_id=client_chat_id,
            history_text=text,
            client_message=client_message,
            manager_chat_id=chat_id,
            bot_token=bot_token,
            raise_on_failure=use_plan,
            notify_manager_on_failure=True,
        )

    async def _get_open_escalation_for_update(
        self, escalation_id: UUID, customer_id: UUID
    ) -> EscalationEvent | None:
        result = await self._session.execute(
            select(EscalationEvent)
            .where(
                EscalationEvent.id == escalation_id,
                EscalationEvent.customer_id == customer_id,
                EscalationEvent.status == "open",
            )
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def _deliver_manager_reply(
        self,
        *,
        escalation: EscalationEvent,
        escalation_service: EscalationService,
        chat_service: ChatService,
        manager_id: UUID,
        client_chat_id: int,
        history_text: str,
        client_message: str,
        manager_chat_id: int,
        bot_token: str,
        raise_on_failure: bool,
        notify_manager_on_failure: bool,
    ) -> None:
        delivered = await self._send_message(bot_token, client_chat_id, client_message)
        if not delivered:
            if notify_manager_on_failure:
                await self._send_message(
                    bot_token,
                    manager_chat_id,
                    " Не удалось отправить ответ клиенту. Эскалация осталась открытой.",
                )
            if raise_on_failure:
                raise TelegramDeliveryError(
                    f"Telegram manager reply delivery failed for escalation "
                    f"{escalation.id}",
                    answer=client_message,
                )
            return

        # История диалога и закрытие эскалации фиксируются только после
        # фактической доставки ответа клиенту.
        await chat_service.append_message(
            dialog_id=escalation.dialog_id,
            role="assistant",
            content=history_text,
            message_metadata={"manager_id": str(manager_id), "source": "telegram"},
        )
        await escalation_service.resolve_escalation(
            escalation_id=escalation.id,
            user_id=manager_id,
            notes=f"Ответ отправлен клиенту: {history_text[:100]}...",
        )
        dialog = await chat_service.get_dialog(escalation.dialog_id)
        if dialog:
            dialog.status = "active"
            await self._session.flush()

        await self._session.commit()
        await self._send_message(
            bot_token, manager_chat_id, " Ответ отправлен клиенту."
        )

    async def complete_manager_reply_plan(
        self,
        *,
        customer_id: UUID,
        escalation_id: UUID,
        dialog_id: UUID,
        manager_id: UUID,
        client_chat_id: int,
        manager_chat_id: int,
        client_message: str,
        bot_token: str,
    ) -> None:
        """Повторно выполнить сохранённый план ответа менеджера.

        Если эскалация уже закрыта предыдущей успешной попыткой — ничего не
        отправляем и не дублируем историю.
        """
        escalation = await self._get_open_escalation_for_update(
            escalation_id, customer_id
        )
        if escalation is None:
            return
        if escalation.dialog_id != dialog_id:
            logger.warning(
                "telegram_manager_plan_dialog_mismatch",
                escalation_id=str(escalation_id),
            )
            return
        history_text = client_message
        if history_text.startswith(_MANAGER_REPLY_PREFIX):
            history_text = history_text[len(_MANAGER_REPLY_PREFIX) :]
        chat_service = ChatService(self._session, customer_id)
        escalation_service = EscalationService(self._session, customer_id)
        await self._deliver_manager_reply(
            escalation=escalation,
            escalation_service=escalation_service,
            chat_service=chat_service,
            manager_id=manager_id,
            client_chat_id=client_chat_id,
            history_text=history_text,
            client_message=client_message,
            manager_chat_id=manager_chat_id,
            bot_token=bot_token,
            raise_on_failure=True,
            notify_manager_on_failure=False,
        )

    async def _send_message(self, bot_token: str, chat_id: int, text: str) -> bool:
        """Отправить сообщение в Telegram; вернуть результат доставки."""
        client = TelegramClient(bot_token)
        try:
            return bool(await client.send_message(chat_id=chat_id, text=text))
        finally:
            await client.close()
