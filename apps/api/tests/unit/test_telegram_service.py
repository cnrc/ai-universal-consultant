from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.api.v1.routers.telegram import telegram_webhook
from app.core.crypto import encrypt_value
from app.models.telegram import TelegramBotConfig
from app.schemas.agent import AgentReplyResponse
from app.schemas.telegram import (
    TelegramChat,
    TelegramMessage,
    TelegramUpdate,
    TelegramUser,
    TelegramWebhookResponse,
)
from app.services.telegram import TelegramService

pytestmark = pytest.mark.unit

UNIT_TOKEN = "123456789:AAH_unit_test_token_0123456789abcdef"


@pytest.fixture
def customer_id() -> UUID:
    return uuid4()


@pytest.fixture
def agent_id() -> UUID:
    return uuid4()


@pytest.fixture
def bot_config(customer_id: UUID, agent_id: UUID) -> MagicMock:
    config = MagicMock(spec=TelegramBotConfig)
    config.id = uuid4()
    config.customer_id = customer_id
    config.agent_id = agent_id
    config.bot_telegram_id = 123456789
    config.pending_bot_telegram_id = None
    config.pending_operation = None
    config.pending_webhook_secret_token = None
    config.pending_bot_token_encrypted = None
    config.bot_username = "unit_bot"
    config.bot_first_name = "Unit Bot"
    # В router-тесте decrypt_value не патчится, поэтому шифртекст реальный.
    config.bot_token_encrypted = encrypt_value(UNIT_TOKEN)
    config.is_active = True
    config.webhook_status = "configured"
    config.webhook_secret_token = None
    return config


@pytest.fixture
def mock_session() -> MagicMock:
    session = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=result)
    return session


class TestTelegramService:
    async def test_handle_webhook_success(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
        customer_id: UUID,
        agent_id: UUID,
    ):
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
                bot_config=bot_config,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name="Test User",
            )

            mock_agent_service.reply_with_chat.assert_called_once_with(
                agent_id=agent_id,
                message="Привет!",
                lead_external_id="67890:12345",
                platform="telegram",
                lead_name="Test User",
            )
            mock_tg_client.send_message.assert_called_once_with(
                chat_id=12345,
                text="Привет! Чем могу помочь?",
            )

    async def test_handle_webhook_bot_disabled(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
    ):
        bot_config.is_active = False

        service = TelegramService(mock_session)

        with patch("app.services.telegram.logger") as mock_logger:
            await service.handle_webhook(
                bot_config=bot_config,
                chat_id=12345,
                text="Привет!",
                from_id=67890,
                from_name=None,
            )

            mock_logger.warning.assert_called_once_with(
                "telegram_bot_disabled",
                bot_id=str(bot_config.id),
            )

    async def test_handle_webhook_send_fails(
        self,
        mock_session: MagicMock,
        bot_config: MagicMock,
        customer_id: UUID,
        agent_id: UUID,
    ):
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

            with pytest.raises(RuntimeError):
                await service.handle_webhook(
                    bot_config=bot_config,
                    chat_id=12345,
                    text="Привет!",
                    from_id=67890,
                    from_name=None,
                )

            mock_logger.error.assert_any_call(
                "telegram_send_failed",
                bot_id=str(bot_config.id),
                chat_id=12345,
            )


class TestTelegramWebhookRouter:
    """Тесты роутера telegram_webhook."""

    async def test_webhook_deduplication(
        self,
        bot_config: MagicMock,
        customer_id: UUID,
        agent_id: UUID,
    ):
        """Два запроса с одинаковым update_id, агент и Telegram вызываются только один раз."""
        bot_config.webhook_secret_token = "test_secret"

        user = TelegramUser(id=111, first_name="Test")
        chat = TelegramChat(id=222, type="private")
        msg = TelegramMessage(
            message_id=1,
            **{"from": user},
            chat=chat,
            date=0,
            text="hello",
        )

        payload = TelegramUpdate(
            update_id=99999,
            message=msg,
        )

        async def bot_config_result():
            r = MagicMock()
            r.scalar_one_or_none.return_value = bot_config
            return r

        from uuid import uuid4

        from app.services.telegram_updates import TelegramUpdateClaim

        mock_svc_instance = AsyncMock()
        process_claim = TelegramUpdateClaim(
            action="process", row_id=uuid4(), claim_token="claim-1", chat_id=222
        )
        duplicate_claim = TelegramUpdateClaim(
            action="duplicate", row_id=uuid4(), chat_id=222
        )

        with (
            patch(
                "app.api.v1.routers.telegram.TelegramService",
                return_value=mock_svc_instance,
            ),
            patch(
                "app.api.v1.routers.telegram.claim_telegram_update",
                AsyncMock(side_effect=[process_claim, duplicate_claim]),
            ) as mock_claim,
            patch(
                "app.api.v1.routers.telegram.mark_update_delivered", AsyncMock()
            ) as mock_delivered,
        ):
            session1 = AsyncMock()
            session1.execute = AsyncMock(
                side_effect=[
                    await bot_config_result(),
                    await bot_config_result(),
                ]
            )

            result1 = await telegram_webhook(
                bot_id=bot_config.id,
                payload=payload,
                db=session1,
                x_telegram_bot_api_secret_token="test_secret",
            )
            assert isinstance(result1, TelegramWebhookResponse)
            assert result1.status == "ok"
            mock_svc_instance.handle_webhook.assert_awaited_once()
            mock_delivered.assert_awaited_once_with(
                session1, process_claim.row_id, "claim-1"
            )

            mock_svc_instance.handle_webhook.reset_mock()

            session2 = AsyncMock()
            session2.execute = AsyncMock(side_effect=[await bot_config_result()])

            result2 = await telegram_webhook(
                bot_id=bot_config.id,
                payload=payload,
                db=session2,
                x_telegram_bot_api_secret_token="test_secret",
            )
            assert isinstance(result2, TelegramWebhookResponse)
            assert result2.status == "ok"
            mock_claim.assert_awaited()
            mock_svc_instance.handle_webhook.assert_not_awaited()
            assert mock_delivered.await_count == 1
