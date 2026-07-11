from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.models.telegram import TelegramBotConfig
from app.schemas.agent import AgentReplyResponse
from app.services.telegram import TelegramService

pytestmark = pytest.mark.unit


@pytest.fixture
def bot_id() -> UUID:
    return uuid4()


@pytest.fixture
def customer_id() -> UUID:
    return uuid4()


@pytest.fixture
def agent_id() -> UUID:
    return uuid4()


@pytest.fixture
def bot_config(customer_id: UUID, agent_id: UUID, bot_id: UUID) -> MagicMock:
    config = MagicMock(spec=TelegramBotConfig)
    config.id = bot_id
    config.customer_id = customer_id
    config.agent_id = agent_id
    config.bot_token_encrypted = b"v1:encrypted_token"
    config.is_active = True
    return config


@pytest.fixture
def mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    return session


class TestTelegramService:
    async def test_handle_webhook_success(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
        customer_id: UUID,
        agent_id: UUID,
    ):
        scalar_mock = MagicMock()
        scalar_mock.scalar_one_or_none = MagicMock(return_value=bot_config)
        mock_session.execute.return_value = scalar_mock

        service = TelegramService(mock_session)

        with (
            patch("app.services.telegram.ChatService") as mock_chat_service_class,
            patch("app.services.telegram.AgentService") as mock_agent_service_class,
            patch("app.services.telegram.TelegramClient") as mock_tg_client_class,
            patch(
                "app.services.telegram.decrypt_value",
                return_value="decrypted:token",
            ),
        ):
            mock_agent_service = MagicMock()
            mock_agent_service.reply_with_chat = AsyncMock(
                return_value=AgentReplyResponse(
                    answer="Привет! Чем могу помочь?",
                    used_chunks=[],
                    confidence=0.95,
                    intent="greeting",
                    need_escalation=False,
                    suggested_order_items=[],
                )
            )
            mock_agent_service_class.return_value = mock_agent_service

            mock_chat_service = MagicMock()
            mock_chat_service_class.return_value = mock_chat_service

            mock_tg_client = AsyncMock()
            mock_tg_client.send_message = AsyncMock(return_value=True)
            mock_tg_client.close = AsyncMock()
            mock_tg_client_class.return_value = mock_tg_client

            await service.handle_webhook(
                bot_id=bot_config.id,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name="Test User",
            )

            mock_agent_service.reply_with_chat.assert_called_once_with(
                agent_id=agent_id,
                message="Привет!",
                lead_external_id="67890",
                platform="telegram",
                lead_name="Test User",
            )
            mock_tg_client.send_message.assert_called_once_with(
                chat_id=12345,
                text="Привет! Чем могу помочь?",
            )

    async def test_handle_webhook_bot_not_found(
        self, mock_session: MagicMock, bot_id: UUID
    ):
        scalar_mock = MagicMock()
        scalar_mock.scalar_one_or_none = MagicMock(return_value=None)
        mock_session.execute.return_value = scalar_mock

        service = TelegramService(mock_session)

        with patch("app.services.telegram.logger") as mock_logger:
            await service.handle_webhook(
                bot_id=bot_id,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name=None,
            )

            mock_logger.error.assert_called_once_with(
                "telegram_bot_not_found",
                bot_id=str(bot_id),
            )

    async def test_handle_webhook_bot_disabled(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
        bot_id: UUID,
    ):
        bot_config.is_active = False
        scalar_mock = MagicMock()
        scalar_mock.scalar_one_or_none = MagicMock(return_value=bot_config)
        mock_session.execute.return_value = scalar_mock

        service = TelegramService(mock_session)

        with patch("app.services.telegram.logger") as mock_logger:
            await service.handle_webhook(
                bot_id=bot_id,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name=None,
            )

            mock_logger.warning.assert_called_once_with(
                "telegram_bot_disabled",
                bot_id=str(bot_id),
            )

    async def test_handle_webhook_send_fails(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
        bot_id: UUID,
        customer_id: UUID,
        agent_id: UUID,
    ):
        scalar_mock = MagicMock()
        scalar_mock.scalar_one_or_none = MagicMock(return_value=bot_config)
        mock_session.execute.return_value = scalar_mock

        service = TelegramService(mock_session)

        with (
            patch("app.services.telegram.ChatService") as mock_chat_service_class,
            patch("app.services.telegram.AgentService") as mock_agent_service_class,
            patch("app.services.telegram.TelegramClient") as mock_tg_client_class,
            patch(
                "app.services.telegram.decrypt_value",
                return_value="decrypted:token",
            ),
            patch("app.services.telegram.logger") as mock_logger,
        ):
            mock_agent_service = MagicMock()
            mock_agent_service.reply_with_chat = AsyncMock(
                return_value=AgentReplyResponse(
                    answer="Ответ",
                    used_chunks=[],
                    confidence=0.9,
                    intent="other",
                    need_escalation=False,
                    suggested_order_items=[],
                )
            )
            mock_agent_service_class.return_value = mock_agent_service
            mock_chat_service_class.return_value = MagicMock()

            mock_tg_client = AsyncMock()
            mock_tg_client.send_message = AsyncMock(return_value=False)
            mock_tg_client.close = AsyncMock()
            mock_tg_client_class.return_value = mock_tg_client

            await service.handle_webhook(
                bot_id=bot_id,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name=None,
            )

            mock_logger.error.assert_any_call(
                "telegram_send_failed",
                bot_id=str(bot_id),
                chat_id=12345,
            )
