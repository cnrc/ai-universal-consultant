import asyncio
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from sqlalchemy import select

from app.api.v1.routers.telegram import telegram_webhook
from app.core.crypto import encrypt_value
from app.models.phase2 import CustomerAccount
from app.models.telegram import TelegramBotConfig, TelegramProcessedUpdate
from app.repositories.base import BaseRepository
from app.schemas.agent import AgentCreate, AgentReplyResponse
from app.schemas.llm_provider_config import LlmProviderConfigCreate
from app.schemas.prompt_template import PromptTemplateCreate
from app.schemas.telegram import (
    TelegramChat,
    TelegramMessage,
    TelegramUpdate,
    TelegramUser,
)
from app.services.agent import AgentService
from app.services.llm_provider_config import LlmProviderConfigService
from app.services.prompt_template import PromptTemplateService
from app.services.telegram import TelegramService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "Webhook Test Tenant") -> UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


async def _create_prompt(session, cid: UUID, name: str = "default") -> UUID:
    svc = PromptTemplateService(session, cid)
    pt = await svc.create(
        PromptTemplateCreate(name=name, template_text="You are a helpful assistant.")
    )
    await session.commit()
    return pt.id


async def _create_provider(session, cid: UUID) -> UUID:
    svc = LlmProviderConfigService(session, cid)
    pc = await svc.create(
        LlmProviderConfigCreate(
            provider_type="timeweb",
            model_name="deepseek/deepseek-v4-flash",
            api_key_plaintext="sk-test-key",
        )
    )
    await session.commit()
    return pc.id


async def _create_agent(session, cid: UUID) -> UUID:
    svc = AgentService(session, cid)
    agent = await svc.create(AgentCreate(name="Telegram Bot Agent"))
    await session.commit()
    return agent.id


async def _create_bot_config(session, cid: UUID, agent_id: UUID) -> UUID:
    config = TelegramBotConfig(
        customer_id=cid,
        agent_id=agent_id,
        bot_token_encrypted=encrypt_value("123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"),
        bot_telegram_id=123456,
        bot_username="test_bot",
        webhook_status="configured",
        is_active=True,
    )
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config.id


class TestTelegramWebhook:
    async def test_webhook_full_flow(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)

            pt_id = await _create_prompt(session, cid)
            pc_id = await _create_provider(session, cid)

            svc = AgentService(session, cid)
            agent = await svc.create(
                AgentCreate(
                    name="Telegram Bot",
                    prompt_template_id=pt_id,
                    provider_config_id=pc_id,
                )
            )
            await session.commit()
            agent_id = agent.id

            bot_id = await _create_bot_config(session, cid, agent_id)

            result = await session.execute(
                select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
            )
            bot_config = result.scalar_one()

            with (
                patch(
                    "app.services.telegram.decrypt_value",
                    return_value="decrypted:token",
                ),
                patch("app.services.telegram.TelegramClient") as mock_tg_class,
                patch.object(AgentService, "reply_with_chat") as mock_reply,
            ):
                mock_reply.return_value = AgentReplyResponse(
                    answer="Привет! Чем могу помочь?",
                    used_chunks=[],
                    confidence=0.95,
                    intent="greeting",
                    need_escalation=False,
                    suggested_order_items=[],
                )

                mock_tg = AsyncMock()
                mock_tg.send_message = AsyncMock(return_value=True)
                mock_tg.close = AsyncMock()
                mock_tg_class.return_value = mock_tg

                service = TelegramService(session)
                await service.handle_webhook(
                    bot_config=bot_config,
                    chat_id=67890,
                    text="Привет",
                    from_id=67890,
                    from_name="Test User",
                )

                mock_reply.assert_called_once_with(
                    agent_id=agent_id,
                    message="Привет",
                    lead_external_id="67890:67890",
                    platform="telegram",
                    lead_name="Test User",
                )
                mock_tg.send_message.assert_called_once_with(
                    chat_id=67890,
                    text="Привет! Чем могу помочь?",
                )

    async def test_webhook_reply_error(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            agent_id = await _create_agent(session, cid)
            bot_id = await _create_bot_config(session, cid, agent_id)

            result = await session.execute(
                select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
            )
            bot_config = result.scalar_one()

            with (
                patch(
                    "app.services.telegram.decrypt_value",
                    return_value="decrypted:token",
                ),
                patch("app.services.telegram.TelegramClient") as mock_tg_class,
                patch.object(AgentService, "reply_with_chat") as mock_reply,
            ):
                mock_reply.side_effect = Exception("LLM provider unavailable")

                mock_tg_class.return_value = AsyncMock()

                service = TelegramService(session)
                with pytest.raises(Exception):
                    await service.handle_webhook(
                        bot_config=bot_config,
                        chat_id=22222,
                        text="Trigger error",
                        from_id=22222,
                        from_name=None,
                    )


class TestTelegramWebhookConcurrency:
    """Тесты конкурентного доступа к telegram_webhook."""

    async def test_concurrent_deduplication(self, session_factory):
        """Два параллельных запроса с одинаковым update_id."""
        async with session_factory() as session:
            cid = await _create_tenant(session)
            agent_id = await _create_agent(session, cid)
            bot_id = await _create_bot_config(session, cid, agent_id)

            result = await session.execute(
                select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
            )
            bot_config = result.scalar_one()

            bot_config.webhook_secret_token = "test_secret"
            await session.commit()

        with (
            patch(
                "app.services.telegram.decrypt_value",
                return_value="decrypted:token",
            ),
            patch("app.services.telegram.TelegramClient") as mock_tg_class,
            patch.object(AgentService, "reply_with_chat") as mock_reply,
        ):
            mock_reply.return_value = AgentReplyResponse(
                answer="Ответ",
                used_chunks=[],
                confidence=0.9,
                intent="other",
                need_escalation=False,
                suggested_order_items=[],
            )
            mock_tg = AsyncMock()
            mock_tg.send_message = AsyncMock(return_value=True)
            mock_tg.close = AsyncMock()
            mock_tg_class.return_value = mock_tg

            user = TelegramUser(id=333, first_name="Concurrent")
            chat = TelegramChat(id=444, type="private")
            msg = TelegramMessage(
                message_id=1,
                **{"from": user},
                chat=chat,
                date=0,
                text="concurrent test",
            )
            payload = TelegramUpdate(update_id=77777, message=msg)

            from fastapi import HTTPException

            async def call_webhook():
                async with session_factory() as db:
                    try:
                        return await telegram_webhook(
                            bot_id=bot_id,
                            payload=payload,
                            db=db,
                            x_telegram_bot_api_secret_token="test_secret",
                        )
                    except HTTPException as exc:
                        return exc

            results = await asyncio.gather(call_webhook(), call_webhook())

            # Дубликат во время активной обработки получает 503 (Telegram
            # повторит позже), а не подтверждённый 200.
            assert all(
                getattr(r, "status", None) == "ok"
                or getattr(r, "status_code", None) == 503
                for r in results
            )
            assert any(getattr(r, "status", None) == "ok" for r in results)
            mock_reply.assert_called_once()
            mock_tg.send_message.assert_called_once()

        async with session_factory() as session:
            dedup_rows = (
                (
                    await session.execute(
                        select(TelegramProcessedUpdate).where(
                            TelegramProcessedUpdate.bot_id == bot_id,
                            TelegramProcessedUpdate.update_id == 77777,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(dedup_rows) == 1
