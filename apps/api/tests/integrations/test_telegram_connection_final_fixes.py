"""Регрессионные тесты финального раунда ревью Telegram-подключения."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.crypto import decrypt_value, encrypt_value
from app.models.chat import Dialog, DialogMessage, Lead
from app.models.orders import EscalationEvent
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import (
    TelegramBotConfig,
    TelegramProcessedUpdate,
    TelegramWebhookRemoval,
)
from app.repositories.telegram import (
    TelegramWebhookRemovalRepository,
    list_unresolved_legacy_bot_configs_global,
)
from app.schemas.agent import AgentCreate
from app.schemas.llm_provider_config import LlmProviderConfigCreate
from app.schemas.telegram import (
    TelegramChat,
    TelegramMessage,
    TelegramUpdate,
    TelegramUser,
)
from app.services.agent import AgentService
from app.services.chat import ChatService
from app.services.customer_account import CustomerAccountService
from app.services.escalation import EscalationService
from app.services.llm_provider_config import LlmProviderConfigService
from app.services.telegram import TelegramDeliveryError, TelegramService
from app.services.telegram_connection import (
    TelegramConnectionError,
    TelegramConnectionService,
    TelegramWebhookRemovalError,
    retry_pending_webhook_removals,
)
from app.services.telegram_recovery import recover_legacy_telegram_connections
from app.api.v1.routers.telegram import telegram_webhook
from tests.integrations.telegram_fake import (
    BOT_A,
    BOT_B,
    BOT_C,
    TOKEN_A,
    TOKEN_B,
    TOKEN_C,
    FakeTelegram,
    expected_webhook_url,
    install_fake_telegram,
)

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    return install_fake_telegram(monkeypatch)


async def _seed_tenant(session_factory, *, agents: int = 1):
    async with session_factory() as session:
        tenant = CustomerAccount(id=uuid4(), name=f"Tenant {uuid4()}")
        user = User(
            id=uuid4(),
            customer_id=tenant.id,
            email=f"u-{uuid4()}@test.com",
            password_hash="hash",
            role="admin",
        )
        session.add_all([tenant, user])
        await session.flush()
        agent_ids = []
        for i in range(agents):
            aid = uuid4()
            session.add(Agent(id=aid, customer_id=tenant.id, name=f"Agent {i}"))
            agent_ids.append(aid)
        await session.commit()
        return user, agent_ids


async def _config(session_factory, agent_id) -> TelegramBotConfig | None:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        return cast(TelegramBotConfig | None, result.scalar_one_or_none())


async def _connect(session_factory, user, agent_id, token=TOKEN_A):
    async with session_factory() as session:
        service = TelegramConnectionService(session, user.customer_id, user)
        return await service.connect(agent_id, token)


def _webhook_payload(update_id: int, text: str = "Привет") -> TelegramUpdate:
    user = TelegramUser(id=777, first_name="Client")
    chat = TelegramChat(id=555, type="private")
    msg = TelegramMessage(
        message_id=1,
        **{"from": user},
        chat=chat,
        date=0,
        text=text,
    )
    return TelegramUpdate(update_id=update_id, message=msg)


async def _post_webhook(session_factory, config_id, secret: str, update_id: int):
    async with session_factory() as session:
        return await telegram_webhook(
            bot_id=config_id,
            payload=_webhook_payload(update_id),
            db=session,
            x_telegram_bot_api_secret_token=secret,
        )


class FakeSender:
    """Fake TelegramClient для отправки ответов (управляемый сбой первой отправки)."""

    calls: list[tuple[str, int, str, bool]] = []
    fail_first: bool = False

    def __init__(self, token: str) -> None:
        self._token = token

    async def send_message(self, chat_id: int, text: str) -> bool:
        should_fail = FakeSender.fail_first and not FakeSender.calls
        FakeSender.calls.append((self._token, chat_id, text, not should_fail))
        return not should_fail

    async def close(self) -> None:
        pass


class FakeLLMProvider:
    calls: int = 0
    need_escalation: bool = False

    async def generate(self, messages, budget=None):
        FakeLLMProvider.calls += 1
        return json.dumps(
            {
                "answer": "Ответ агента",
                "intent": "other",
                "need_escalation": FakeLLMProvider.need_escalation,
                "confidence": 0.9,
                "suggested_order_items": [],
            },
            ensure_ascii=False,
        )


class TestUpdateDelivery:
    async def test_failed_send_retry_delivers_saved_answer_without_duplicate_work(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            provider = await LlmProviderConfigService(session, user.customer_id).create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="sk-test-key",
                )
            )
            agent = await AgentService(session, user.customer_id).create(
                AgentCreate(name="Delivery Agent", provider_config_id=provider.id)
            )
            await session.commit()
            agent_id = agent.id

        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        secret = cfg.webhook_secret_token

        FakeSender.calls = []
        FakeSender.fail_first = True
        FakeLLMProvider.calls = 0
        FakeLLMProvider.need_escalation = False
        monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
        monkeypatch.setattr(
            "app.services.agent.create_llm_provider",
            lambda provider_type, config: FakeLLMProvider(),
        )

        # Первая доставка: ответ сформирован и сохранён, но sendMessage упал.
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(session_factory, cfg.id, secret, update_id=501)
        assert len(FakeSender.calls) == 1
        assert FakeSender.calls[0][3] is False
        assert FakeSender.calls[0][2] == "Ответ агента"
        assert FakeLLMProvider.calls == 1

        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 501,
                    )
                )
            ).scalar_one()
            from app.services.telegram_updates import decode_update_response_text

            assert processed.status == "failed"
            assert processed.response_text is not None
            assert "Ответ агента" not in processed.response_text
            assert (
                decode_update_response_text(processed.response_text) == "Ответ агента"
            )
            dialog = (
                await session.execute(
                    select(Dialog).where(Dialog.agent_id == cfg.agent_id)
                )
            ).scalar_one()
            messages = (
                (
                    await session.execute(
                        select(DialogMessage)
                        .where(DialogMessage.dialog_id == dialog.id)
                        .order_by(DialogMessage.created_at, DialogMessage.id)
                    )
                )
                .scalars()
                .all()
            )
            assert sorted((m.role, m.content) for m in messages) == sorted(
                [("user", "Привет"), ("assistant", "Ответ агента")]
            )

        # Telegram повторяет тот же update_id: ответ доставляется из
        # сохранённого состояния, агент повторно не вызывается.
        FakeSender.fail_first = False
        result = await _post_webhook(session_factory, cfg.id, secret, update_id=501)
        assert result.status == "ok"
        assert len(FakeSender.calls) == 2
        assert FakeSender.calls[1][3] is True
        assert FakeSender.calls[1][2] == "Ответ агента"
        assert FakeLLMProvider.calls == 1

        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 501,
                    )
                )
            ).scalar_one()
            assert processed.status == "delivered"
            all_messages = (
                (await session.execute(select(DialogMessage))).scalars().all()
            )
            assert len(all_messages) == 2

        # Повторная доставка уже доставленного update подавляется.
        result_dup = await _post_webhook(session_factory, cfg.id, secret, update_id=501)
        assert result_dup.status == "ok"
        assert len(FakeSender.calls) == 2

    async def test_redelivery_uses_stored_chat_and_clears_response_after_delivery(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            provider = await LlmProviderConfigService(session, user.customer_id).create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="sk-test-key",
                )
            )
            agent_row = await session.get(Agent, agent_id)
            assert agent_row is not None
            agent_row.provider_config_id = provider.id
            await session.commit()
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        secret = cfg.webhook_secret_token

        FakeSender.calls = []
        FakeSender.fail_first = True
        FakeLLMProvider.calls = 0
        FakeLLMProvider.need_escalation = False
        monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
        monkeypatch.setattr(
            "app.services.agent.create_llm_provider",
            lambda provider_type, config: FakeLLMProvider(),
        )
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(session_factory, cfg.id, secret, update_id=601)
        assert FakeSender.calls[0][1] == 555

        # Повторная доставка с тем же update_id, но с другим chat_id в payload:
        # ответ должен уйти в исходный чат 555, а не в 999.
        retry_payload = TelegramUpdate(
            update_id=601,
            message=TelegramMessage(
                message_id=2,
                **{"from": TelegramUser(id=777, first_name="Client")},
                chat=TelegramChat(id=999, type="private"),
                date=0,
                text="Привет",
            ),
        )
        FakeSender.fail_first = False
        async with session_factory() as session:
            result = await telegram_webhook(
                bot_id=cfg.id,
                payload=retry_payload,
                db=session,
                x_telegram_bot_api_secret_token=secret,
            )
        assert result.status == "ok"
        assert FakeSender.calls[1][1] == 555
        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 601,
                    )
                )
            ).scalar_one()
            assert processed.status == "delivered"
            assert processed.response_text is None
            assert processed.claim_token is None

    async def test_need_escalation_creates_single_escalation(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            provider = await LlmProviderConfigService(session, user.customer_id).create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="sk-test-key",
                )
            )
            agent = await AgentService(session, user.customer_id).create(
                AgentCreate(name="Escalation Agent", provider_config_id=provider.id)
            )
            await session.commit()
            agent_id = agent.id

        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        FakeSender.calls = []
        FakeSender.fail_first = False
        FakeLLMProvider.calls = 0
        FakeLLMProvider.need_escalation = True
        try:
            monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
            monkeypatch.setattr(
                "app.services.agent.create_llm_provider",
                lambda provider_type, config: FakeLLMProvider(),
            )
            result = await _post_webhook(
                session_factory, cfg.id, cfg.webhook_secret_token, update_id=602
            )
            assert result.status == "ok"
        finally:
            FakeLLMProvider.need_escalation = False
        async with session_factory() as session:
            escalations = (
                (
                    await session.execute(
                        select(EscalationEvent).where(
                            EscalationEvent.agent_id == cfg.agent_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(escalations) == 1


class TestConfigureDurableIntent:
    async def test_missing_secret_commit_failure_keeps_secret_and_accepts_updates(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            cfg = TelegramBotConfig(
                id=uuid4(),
                customer_id=user.customer_id,
                agent_id=agent_id,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=BOT_A.bot_id,
                bot_username="bot_a",
                webhook_secret_token=None,
                webhook_status="pending",
                is_active=False,
            )
            session.add(cfg)
            await session.commit()
            cfg_id = cfg.id
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg_id),
            "secret": "",
            "token": TOKEN_A,
        }

        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            original_commit = service._commit

            async def flaky_commit(operation: str):
                if operation == "configure_result":
                    await session.rollback()
                    raise TelegramConnectionError(
                        503,
                        "storage_error",
                        "Не удалось сохранить настройки подключения. Попробуйте ещё раз.",
                    )
                await original_commit(operation)

            monkeypatch.setattr(service, "_commit", flaky_commit)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.configure_webhook(agent_id)
            assert exc.value.code == "storage_error"

        # setWebhook уже применён, но секрет был сохранён durable-intent'ом ДО
        # внешнего вызова — он есть в БД и в Telegram.
        actual_secret = FakeTelegram.webhooks[BOT_A.bot_id]["secret"]
        assert actual_secret
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg_id)
            assert row is not None
            assert row.webhook_status == "pending"
            assert row.webhook_secret_token == actual_secret
            assert row.bot_telegram_id == BOT_A.bot_id

        handled: list[str] = []

        async def fake_handle(
            self,
            bot_config,
            chat_id,
            text,
            from_id,
            from_name,
            bot_token=None,
            using_pending=False,
        ):
            handled.append(bot_token or "")

        monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
        accepted = await _post_webhook(session_factory, cfg_id, actual_secret, 701)
        assert accepted.status == "ok"
        assert handled == [TOKEN_A]

        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.configure_webhook(agent_id)
        assert state.status == "active"
        recovered = await _config(session_factory, agent_id)
        assert recovered is not None
        assert recovered.webhook_status == "configured"
        assert recovered.is_active is True
        assert recovered.webhook_secret_token == actual_secret


class TestLegacyUniquenessWithPending:
    async def test_legacy_active_bot_with_pending_is_ignored_for_other_agent(
        self, session_factory
    ):
        user1, (agent1,) = await _seed_tenant(session_factory)
        user2, (agent2,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            row = TelegramBotConfig(
                id=uuid4(),
                customer_id=user1.customer_id,
                agent_id=agent1,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=None,
                webhook_secret_token="s-a",
                webhook_status="legacy_unverified",
                is_active=True,
                pending_bot_token_encrypted=encrypt_value(TOKEN_B),
                pending_bot_telegram_id=BOT_B.bot_id,
                pending_webhook_secret_token="s-b",
                pending_operation="replace",
                pending_started_at=datetime.now(timezone.utc),
            )
            session.add(row)
            await session.commit()
            legacy_id = row.id

        async with session_factory() as session:
            unresolved = await list_unresolved_legacy_bot_configs_global(session)
            assert legacy_id in [c.id for c in unresolved]

        # Legacy игнорируется и не блокирует подключение того же бота другим
        # агентом через новую версию.
        state = await _connect(session_factory, user2, agent2, TOKEN_A)
        assert state.status == "active"
        new_cfg = await _config(session_factory, agent2)
        assert new_cfg is not None
        assert new_cfg.bot_telegram_id == BOT_A.bot_id
        legacy = await _config(session_factory, agent1)
        assert legacy is not None
        assert legacy.bot_telegram_id is None
        assert legacy.webhook_status == "legacy_unverified"

    async def test_cleanup_ignores_legacy_owner_and_removes_queued_webhook(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            cfg = TelegramBotConfig(
                id=uuid4(),
                customer_id=user.customer_id,
                agent_id=agent_id,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=None,
                webhook_secret_token="s-a",
                webhook_status="legacy_unverified",
                is_active=True,
                pending_bot_token_encrypted=encrypt_value(TOKEN_B),
                pending_bot_telegram_id=BOT_B.bot_id,
                pending_webhook_secret_token="s-b",
                pending_operation="replace",
                pending_started_at=datetime.now(timezone.utc),
            )
            session.add(cfg)
            session.add(
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=cfg.id,
                    bot_telegram_id=BOT_A.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_A),
                    reason="replace",
                    attempts=1,
                )
            )
            await session.commit()
            cfg_id = cfg.id
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg_id),
            "secret": "s-a",
            "token": TOKEN_A,
        }
        FakeTelegram.calls = []
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert jobs == []

    async def test_recovery_sees_conflict_of_legacy_bot_with_pending_replace(
        self, session_factory
    ):
        org = CustomerAccount(id=uuid4(), name=f"Org {uuid4()}")
        a1, a2 = uuid4(), uuid4()
        async with session_factory() as session:
            session.add(org)
            await session.flush()
            session.add_all(
                [
                    Agent(id=a1, customer_id=org.id, name="Agent 1"),
                    Agent(id=a2, customer_id=org.id, name="Agent 2"),
                ]
            )
            row1 = TelegramBotConfig(
                id=uuid4(),
                customer_id=org.id,
                agent_id=a1,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=None,
                webhook_secret_token="s-a",
                webhook_status="legacy_unverified",
                is_active=True,
                pending_bot_token_encrypted=encrypt_value(TOKEN_B),
                pending_bot_telegram_id=BOT_B.bot_id,
                pending_webhook_secret_token="s-b",
                pending_operation="replace",
                pending_started_at=datetime.now(timezone.utc),
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
            row2 = TelegramBotConfig(
                id=uuid4(),
                customer_id=org.id,
                agent_id=a2,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=None,
                webhook_secret_token="s-a2",
                webhook_status="legacy_unverified",
                is_active=True,
                created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            )
            session.add_all([row1, row2])
            await session.commit()
            r1_id, r2_id = row1.id, row2.id

        async with session_factory() as session:
            report = await recover_legacy_telegram_connections(
                session, verify_credentials=False
            )
        assert report["resolved"] == 1
        assert report["conflicts"] == 1
        async with session_factory() as session:
            r1 = await session.get(TelegramBotConfig, r1_id)
            r2 = await session.get(TelegramBotConfig, r2_id)
            assert r1 is not None and r2 is not None
            assert r1.bot_telegram_id == BOT_A.bot_id
            assert r1.pending_bot_telegram_id == BOT_B.bot_id
            assert r2.bot_telegram_id is None
            assert r2.last_operation_error and "Конфликт" in r2.last_operation_error

    async def test_unreadable_legacy_does_not_block_new_connect(self, session_factory):
        user1, (agent1,) = await _seed_tenant(session_factory)
        user2, (agent2,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            session.add(
                TelegramBotConfig(
                    id=uuid4(),
                    customer_id=user1.customer_id,
                    agent_id=agent1,
                    bot_token_encrypted=b"broken-ciphertext",
                    bot_telegram_id=None,
                    webhook_secret_token="s",
                    webhook_status="legacy_unverified",
                    is_active=True,
                )
            )
            await session.commit()
        state = await _connect(session_factory, user2, agent2, TOKEN_B)
        assert state.status == "active"
        row = await _config(session_factory, agent2)
        assert row is not None and row.bot_telegram_id == BOT_B.bot_id


class TestPendingUnreadableCredentials:
    async def _setup_corrupted_pending(self, session_factory, user, agent_id):
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.pending_bot_token_encrypted = b"corrupted-pending"
            row.pending_bot_telegram_id = BOT_B.bot_id
            row.pending_webhook_secret_token = "pending-b"
            row.pending_operation = "replace"
            row.pending_started_at = datetime.now(timezone.utc)
            await session.commit()
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": "pending-b",
            "token": TOKEN_B,
        }
        return cfg

    async def test_disconnect_fails_while_pending_token_unreadable(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        cfg = await self._setup_corrupted_pending(session_factory, user, agent_id)
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.disconnect(agent_id)
        assert exc.value.code == "token_unreadable"
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation == "replace"
        assert row.pending_bot_token_encrypted == b"corrupted-pending"
        assert BOT_A.bot_id in FakeTelegram.webhooks
        assert BOT_B.bot_id in FakeTelegram.webhooks

        # После восстановления читаемости pending-токена отключение снимает
        # оба webhook и удаляет запись.
        async with session_factory() as session:
            db_row = await session.get(TelegramBotConfig, cfg.id)
            assert db_row is not None
            db_row.pending_bot_token_encrypted = encrypt_value(TOKEN_B)
            await session.commit()
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.disconnect(agent_id)
        assert state.status == "not_connected"
        assert await _config(session_factory, agent_id) is None
        assert FakeTelegram.webhooks == {}

    async def test_agent_delete_refused_while_pending_webhook_unresolved(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await self._setup_corrupted_pending(session_factory, user, agent_id)
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = AgentService(session, user.customer_id)
            with pytest.raises(TelegramWebhookRemovalError) as exc:
                await service.delete(agent_id)
        assert exc.value.code == "token_unreadable"
        async with session_factory() as session:
            assert await session.get(Agent, agent_id) is not None
        assert await _config(session_factory, agent_id) is not None
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        assert BOT_B.bot_id in FakeTelegram.webhooks

    async def test_org_delete_refused_while_pending_webhook_unresolved(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await self._setup_corrupted_pending(session_factory, user, agent_id)
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = CustomerAccountService(session)
            with pytest.raises(TelegramWebhookRemovalError) as exc:
                await service.delete(user.customer_id)
        assert exc.value.code == "token_unreadable"
        async with session_factory() as session:
            assert await session.get(CustomerAccount, user.customer_id) is not None
        assert await _config(session_factory, agent_id) is not None
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        assert BOT_B.bot_id in FakeTelegram.webhooks


class TestRemovalJobCreationFailure:
    async def test_replace_keeps_pending_when_removal_job_not_saved(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        before = await _config(session_factory, agent_id)
        assert before is not None
        old_secret = before.webhook_secret_token
        from app.integrations.telegram.client import TelegramApiError

        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )

        async def broken_create(self, **kwargs):
            raise RuntimeError("insert job failed")

        monkeypatch.setattr(TelegramWebhookRemovalRepository, "create", broken_create)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.connect(agent_id, TOKEN_B)
        assert exc.value.code == "storage_error"

        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.bot_telegram_id == BOT_A.bot_id
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == old_secret
        assert row.pending_operation == "replace"
        assert row.pending_bot_token_encrypted is not None
        assert decrypt_value(row.pending_bot_token_encrypted) == TOKEN_B
        pending_secret = row.pending_webhook_secret_token
        assert pending_secret and pending_secret != old_secret
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == pending_secret
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert jobs == []

        handled: list[str] = []

        async def fake_handle(
            self,
            bot_config,
            chat_id,
            text,
            from_id,
            from_name,
            bot_token=None,
            using_pending=False,
        ):
            handled.append(bot_token or "")

        monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
        assert (
            await _post_webhook(session_factory, row.id, old_secret, 801)
        ).status == "ok"
        assert (
            await _post_webhook(session_factory, row.id, pending_secret, 802)
        ).status == "ok"
        assert handled == [TOKEN_A, TOKEN_B]

        # Восстановление: задача создаётся, замена завершается, старый webhook снят.
        monkeypatch.undo()
        monkeypatch.setattr(
            "app.services.telegram_connection.TelegramClient", FakeTelegram
        )
        monkeypatch.setattr(
            settings, "TELEGRAM_WEBHOOK_BASE_URL", "https://app.example.com"
        )
        FakeTelegram.delete_errors.pop(TOKEN_A, None)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.verify_webhook(agent_id)
        assert state.status == "active"
        promoted = await _config(session_factory, agent_id)
        assert promoted is not None
        assert promoted.bot_telegram_id == BOT_B.bot_id
        assert promoted.pending_operation is None
        assert decrypt_value(promoted.bot_token_encrypted) == TOKEN_B
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == pending_secret


class TestVerifyVsReapply:
    async def test_same_url_different_secret_detected_by_reapply_without_token_change(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        secret = cfg.webhook_secret_token
        assert secret
        # Внешний процесс переустановил тот же URL с другим секретом.
        FakeTelegram.webhooks[BOT_A.bot_id]["secret"] = "foreign-secret"

        # Telegram шлёт фактический секрет foreign-secret — backend его отклоняет.
        with pytest.raises(Exception) as exc:
            await _post_webhook(session_factory, cfg.id, "foreign-secret", 901)
        assert getattr(exc.value, "status_code", None) == 403

        handled: list[str] = []

        async def fake_handle(
            self,
            bot_config,
            chat_id,
            text,
            from_id,
            from_name,
            bot_token=None,
            using_pending=False,
        ):
            handled.append(bot_token or "")

        monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            verified = await service.verify_webhook(agent_id)
        # getWebhookInfo подтвердил только URL: секрет не подтверждён.
        assert verified.status == "active"
        assert verified.webhook.verified is True
        assert verified.webhook.signature_verified is False
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == "foreign-secret"

        # Принудительное повторное применение сохранённых настроек (тот же токен).
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            reapplied = await service.configure_webhook(agent_id)
        assert reapplied.status == "active"
        assert reapplied.webhook.signature_verified is True
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == secret
        assert (
            await _post_webhook(session_factory, cfg.id, secret, 902)
        ).status == "ok"
        assert handled == [TOKEN_A]


class TestCleanupQueue:
    async def test_multiple_jobs_with_mixed_results_processed_in_one_call(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        # Задания: успешное A, нечитаемое, падающее C, успешное B.
        base = datetime.now(timezone.utc) - timedelta(minutes=10)
        async with session_factory() as session:
            jobs = [
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=BOT_A.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_A),
                    reason="replace",
                    attempts=1,
                    created_at=base,
                ),
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=None,
                    bot_token_encrypted=b"broken",
                    reason="replace",
                    attempts=1,
                    created_at=base + timedelta(seconds=1),
                ),
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=BOT_C.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_C),
                    reason="replace",
                    attempts=1,
                    created_at=base + timedelta(seconds=2),
                ),
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=BOT_B.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_B),
                    reason="replace",
                    attempts=1,
                    created_at=base + timedelta(seconds=3),
                ),
            ]
            session.add_all(jobs)
            await session.commit()

        for info, token in ((BOT_A, TOKEN_A), (BOT_B, TOKEN_B), (BOT_C, TOKEN_C)):
            FakeTelegram.webhooks[info.bot_id] = {
                "url": "https://app.example.com/old",
                "secret": "old",
                "token": token,
            }
        from app.integrations.telegram.client import TelegramApiError

        FakeTelegram.delete_errors[TOKEN_C] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session, limit=10)
        assert processed == 4
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        assert BOT_C.bot_id in FakeTelegram.webhooks

        async with session_factory() as session:
            remaining = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
        assert len(remaining) == 2
        by_bot = {j.bot_telegram_id: j for j in remaining}
        assert by_bot[None].attempts == 2
        assert by_bot[None].next_attempt_at is not None
        assert by_bot[None].last_error
        assert by_bot[BOT_C.bot_id].attempts == 2
        assert by_bot[BOT_C.bot_id].next_attempt_at is not None
        assert by_bot[BOT_C.bot_id].last_error

        # Следующий проход после backoff: C удаляется, нечитаемое остаётся.
        FakeTelegram.delete_errors.pop(TOKEN_C)
        async with session_factory() as session:
            processed2 = await retry_pending_webhook_removals(
                session, limit=10, now=datetime.now(timezone.utc) + timedelta(hours=2)
            )
        assert processed2 == 2
        assert BOT_C.bot_id not in FakeTelegram.webhooks
        async with session_factory() as session:
            remaining2 = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
        assert len(remaining2) == 1
        assert remaining2[0].bot_telegram_id is None
        assert remaining2[0].bot_token_encrypted == b"broken"

    async def test_fifty_broken_jobs_do_not_starve_healthy_job(self, session_factory):
        from app.integrations.telegram.client import TelegramApiError

        user, _ = await _seed_tenant(session_factory)
        base = datetime.now(timezone.utc) - timedelta(hours=1)
        async with session_factory() as session:
            jobs = [
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=BOT_C.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_C),
                    reason="replace",
                    attempts=1,
                    created_at=base + timedelta(seconds=i),
                )
                for i in range(50)
            ]
            healthy = TelegramWebhookRemoval(
                customer_id=user.customer_id,
                source_config_id=uuid4(),
                bot_telegram_id=BOT_B.bot_id,
                bot_token_encrypted=encrypt_value(TOKEN_B),
                reason="replace",
                attempts=1,
                created_at=base + timedelta(seconds=60),
            )
            session.add_all([*jobs, healthy])
            await session.commit()
            healthy_id = healthy.id

        FakeTelegram.delete_errors[TOKEN_C] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": "https://app.example.com/old",
            "secret": "old",
            "token": TOKEN_B,
        }
        now = datetime.now(timezone.utc)
        async with session_factory() as session:
            first = await retry_pending_webhook_removals(session, limit=50, now=now)
        assert first == 50
        assert BOT_B.bot_id in FakeTelegram.webhooks
        async with session_factory() as session:
            assert await session.get(TelegramWebhookRemoval, healthy_id) is not None

        async with session_factory() as session:
            second = await retry_pending_webhook_removals(session, limit=50, now=now)
        assert second == 1
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        async with session_factory() as session:
            assert await session.get(TelegramWebhookRemoval, healthy_id) is None
            remaining = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
        assert len(remaining) == 50


class TestSmallPoolConcurrency:
    async def test_concurrent_operations_finish_with_pool_size_two(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        small_engine = create_async_engine(
            settings.TEST_DATABASE_URL,
            pool_size=2,
            max_overflow=0,
            pool_pre_ping=False,
        )
        small_factory = async_sessionmaker(bind=small_engine, expire_on_commit=False)
        try:

            async def run(token: str):
                async with small_factory() as session:
                    service = TelegramConnectionService(session, user.customer_id, user)
                    return await service.connect(agent_id, token)

            results = await asyncio.wait_for(
                asyncio.gather(run(TOKEN_A), run(TOKEN_B), run(TOKEN_C), run(TOKEN_A)),
                timeout=20.0,
            )
            assert all(state.status == "active" for state in results)
        finally:
            await small_engine.dispose()

        final = await _config(session_factory, agent_id)
        assert final is not None
        assert final.is_active is True
        assert final.webhook_status == "configured"
        assert decrypt_value(final.bot_token_encrypted) in (
            TOKEN_A,
            TOKEN_B,
            TOKEN_C,
        )
        assert len(FakeTelegram.webhooks) == 1


class TestAgentDeleteDependencies:
    async def test_agent_delete_with_dialogs_refused_and_telegram_intact(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        async with session_factory() as session:
            chat = ChatService(session, user.customer_id)
            lead = await chat.get_or_create_lead(
                external_id="777:555", platform="telegram", name="Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent_id, lead_id=lead.id, platform="telegram"
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="Привет"
            )
            await session.commit()
            dialog_id = dialog.id

        FakeTelegram.calls = []
        async with session_factory() as session:
            service = AgentService(session, user.customer_id)
            with pytest.raises(TelegramWebhookRemovalError) as exc:
                await service.delete(agent_id)
        assert exc.value.status_code == 409
        assert exc.value.code == "agent_has_dependents"
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)

        async with session_factory() as session:
            assert await session.get(Agent, agent_id) is not None
            assert await session.get(Dialog, dialog_id) is not None
            assert await session.get(Lead, lead.id) is not None
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert BOT_A.bot_id in FakeTelegram.webhooks

    async def test_org_delete_with_dialogs_and_connected_bot_removes_everything(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        async with session_factory() as session:
            chat = ChatService(session, user.customer_id)
            lead = await chat.get_or_create_lead(
                external_id="777:555", platform="telegram", name="Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent_id, lead_id=lead.id, platform="telegram"
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="Привет"
            )
            await session.commit()
            dialog_id = dialog.id
        async with session_factory() as session:
            deleted = await CustomerAccountService(session).delete(user.customer_id)
        assert deleted is True
        async with session_factory() as session:
            assert await session.get(CustomerAccount, user.customer_id) is None
            assert await session.get(Dialog, dialog_id) is None
            assert (
                await session.execute(select(TelegramBotConfig))
            ).scalars().all() == []
        assert FakeTelegram.webhooks == {}

    async def test_agent_delete_commit_failure_restores_webhook(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        assert old_secret
        assert cfg.id

        async with session_factory() as session:
            service = AgentService(session, user.customer_id)
            original_commit = session.commit
            calls = {"n": 0}

            async def flaky_commit():
                calls["n"] += 1
                if calls["n"] == 2:
                    raise RuntimeError("final commit failed")
                await original_commit()

            monkeypatch.setattr(session, "commit", flaky_commit)
            with pytest.raises(TelegramWebhookRemovalError) as exc:
                await service.delete(agent_id)
        assert exc.value.status_code == 503

        async with session_factory() as session:
            assert await session.get(Agent, agent_id) is not None
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert row.webhook_secret_token == old_secret
        assert row.webhook_secret_verified_at is not None
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(row.id),
            "secret": old_secret,
            "token": TOKEN_A,
        }

    async def test_org_delete_commit_failure_restores_webhook(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        assert old_secret

        async with session_factory() as session:
            service = CustomerAccountService(session)
            original_commit = session.commit
            calls = {"n": 0}

            async def flaky_commit():
                calls["n"] += 1
                if calls["n"] == 2:
                    raise RuntimeError("final commit failed")
                await original_commit()

            monkeypatch.setattr(session, "commit", flaky_commit)
            with pytest.raises(TelegramWebhookRemovalError) as exc:
                await service.delete(user.customer_id)
        assert exc.value.status_code == 503

        async with session_factory() as session:
            assert await session.get(CustomerAccount, user.customer_id) is not None
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert row.webhook_secret_token == old_secret
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(row.id),
            "secret": old_secret,
            "token": TOKEN_A,
        }


class TestSelfReviewFixes:
    async def test_unknown_inactive_legacy_does_not_block_other_tenants_or_cleanup(
        self, session_factory
    ):
        user1, (agent1,) = await _seed_tenant(session_factory)
        user2, (agent2,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            session.add(
                TelegramBotConfig(
                    id=uuid4(),
                    customer_id=user1.customer_id,
                    agent_id=agent1,
                    bot_token_encrypted=b"broken-ciphertext",
                    bot_telegram_id=None,
                    webhook_secret_token="s",
                    webhook_status="error",
                    is_active=False,
                )
            )
            session.add(
                TelegramWebhookRemoval(
                    customer_id=user1.customer_id,
                    source_config_id=uuid4(),
                    bot_telegram_id=BOT_B.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_B),
                    reason="replace",
                    attempts=1,
                )
            )
            await session.commit()

        # Подключение другого tenant'а не блокируется legacy-строкой.
        state = await _connect(session_factory, user2, agent2, TOKEN_A)
        assert state.status == "active"

        # Cleanup снимает webhook исправного задания, а не удаляет его как
        # «используемое» из-за неизвестной legacy-строки.
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": "https://app.example.com/old",
            "secret": "old",
            "token": TOKEN_B,
        }
        FakeTelegram.calls = []
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert ("delete_webhook", TOKEN_B) in FakeTelegram.calls
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        async with session_factory() as session:
            assert (
                await session.execute(select(TelegramWebhookRemoval))
            ).scalars().all() == []

    async def test_claim_busy_and_fencing_after_stale_takeover(self, session_factory):
        from datetime import timedelta

        from app.services.telegram_updates import (
            claim_telegram_update,
            mark_update_delivered,
            mark_update_reply_ready,
        )

        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        base = datetime.now(timezone.utc)
        async with session_factory() as session:
            first = await claim_telegram_update(
                session,
                bot_config_id=cfg.id,
                telegram_bot_id=BOT_A.bot_id,
                update_id=700,
                chat_id=555,
                now=base,
            )
            assert first.action == "process" and first.claim_token
            second = await claim_telegram_update(
                session,
                bot_config_id=cfg.id,
                telegram_bot_id=BOT_A.bot_id,
                update_id=700,
                chat_id=555,
                now=base,
            )
            assert second.action == "busy"

            takeover = await claim_telegram_update(
                session,
                bot_config_id=cfg.id,
                telegram_bot_id=BOT_A.bot_id,
                update_id=700,
                chat_id=555,
                now=base + timedelta(seconds=121),
            )
            assert takeover.action == "process"
            assert takeover.claim_token and takeover.claim_token != first.claim_token

            # Устаревший захват не может записать ответ или доставку.
            assert (
                await mark_update_reply_ready(
                    session, first.row_id, first.claim_token or "", "old"
                )
                is False
            )
            assert (
                await mark_update_delivered(
                    session, first.row_id, first.claim_token or ""
                )
                is False
            )
            assert await mark_update_reply_ready(
                session, takeover.row_id, takeover.claim_token or "", "new"
            )
            assert await mark_update_delivered(
                session, takeover.row_id, takeover.claim_token or ""
            )

    async def test_replace_with_unreadable_old_token_creates_cleanup_job(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": cfg.webhook_secret_token or "",
            "token": TOKEN_A,
        }
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.bot_token_encrypted = b"broken-old-token"
            await session.commit()

        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.connect(agent_id, TOKEN_B)
        assert state.status == "active"
        assert state.webhook.cleanup_pending is True
        assert BOT_A.bot_id in FakeTelegram.webhooks
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert len(jobs) == 1
            job = jobs[0]
            assert job.bot_token_encrypted == b"broken-old-token"
            assert job.last_error and "не удаётся прочитать" in job.last_error

            # После восстановления ключа cleanup снимает старый webhook.
            job.bot_token_encrypted = encrypt_value(TOKEN_A)
            await session.commit()
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(
                session, now=datetime.now(timezone.utc) + timedelta(minutes=10)
            )
        assert processed == 1
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_B.bot_id in FakeTelegram.webhooks
        promoted = await _config(session_factory, agent_id)
        assert promoted is not None
        assert promoted.bot_telegram_id == BOT_B.bot_id

    async def test_foreign_agent_delete_returns_not_found_without_leak(
        self, session_factory
    ):
        user1, (agent1,) = await _seed_tenant(session_factory)
        user2, _ = await _seed_tenant(session_factory)
        await _connect(session_factory, user1, agent1)
        async with session_factory() as session:
            chat = ChatService(session, user1.customer_id)
            lead = await chat.get_or_create_lead(
                external_id="777:555", platform="telegram", name="Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent1, lead_id=lead.id, platform="telegram"
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="Привет"
            )
            await session.commit()
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = AgentService(session, user2.customer_id)
            assert await service.delete(agent1) is False
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        async with session_factory() as session:
            assert await session.get(Agent, agent1) is not None
        assert BOT_A.bot_id in FakeTelegram.webhooks

    async def test_restore_does_not_resurrect_webhook_of_deleted_config(
        self, session_factory
    ):
        from app.services.telegram_lifecycle import (
            collect_webhook_restore_targets,
            restore_webhooks_after_failed_delete,
        )

        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        targets = collect_webhook_restore_targets([cfg])
        assert targets
        # Конфигурация фактически удалена (например, неоднозначный commit).
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            await session.delete(row)
            await session.commit()
        FakeTelegram.calls = []
        async with session_factory() as session:
            restored = await restore_webhooks_after_failed_delete(session, targets)
        assert restored == 0
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)

    async def test_cleanup_uses_bot_id_from_token_not_stale_job_field(
        self, session_factory
    ):
        user, _ = await _seed_tenant(session_factory)
        async with session_factory() as session:
            session.add(
                TelegramWebhookRemoval(
                    customer_id=user.customer_id,
                    source_config_id=uuid4(),
                    # Повреждённое/устаревшее поле не должно уводить cleanup
                    # на чужого бота.
                    bot_telegram_id=BOT_C.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_A),
                    reason="replace",
                    attempts=1,
                )
            )
            await session.commit()
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": "https://app.example.com/old-a",
            "secret": "old-a",
            "token": TOKEN_A,
        }
        FakeTelegram.webhooks[BOT_C.bot_id] = {
            "url": "https://app.example.com/other-c",
            "secret": "other-c",
            "token": TOKEN_C,
        }
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_C.bot_id in FakeTelegram.webhooks

    async def test_agent_delete_commit_failure_restores_pending_webhook_and_fields(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        pending_secret = "pending-restore-secret"
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.pending_bot_token_encrypted = encrypt_value(TOKEN_B)
            row.pending_bot_telegram_id = BOT_B.bot_id
            row.pending_bot_username = BOT_B.username
            row.pending_bot_first_name = BOT_B.first_name
            row.pending_webhook_secret_token = pending_secret
            row.pending_operation = "replace"
            row.pending_started_at = datetime.now(timezone.utc)
            await session.commit()
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": pending_secret,
            "token": TOKEN_B,
        }

        async with session_factory() as session:
            service = AgentService(session, user.customer_id)
            original_commit = session.commit
            calls = {"n": 0}

            async def flaky_commit():
                calls["n"] += 1
                if calls["n"] == 2:
                    raise RuntimeError("final commit failed")
                await original_commit()

            monkeypatch.setattr(session, "commit", flaky_commit)
            with pytest.raises(TelegramWebhookRemovalError):
                await service.delete(agent_id)

        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert row.webhook_secret_token == old_secret
        assert row.pending_operation == "replace"
        assert row.pending_bot_telegram_id == BOT_B.bot_id
        assert row.pending_bot_token_encrypted is not None
        assert decrypt_value(row.pending_bot_token_encrypted) == TOKEN_B
        assert row.pending_webhook_secret_token == pending_secret
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == pending_secret

    async def test_legacy_disconnect_is_best_effort_even_on_transient_error(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            cfg = TelegramBotConfig(
                id=uuid4(),
                customer_id=user.customer_id,
                agent_id=agent_id,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                bot_telegram_id=None,
                webhook_secret_token="legacy",
                webhook_status="legacy_unverified",
                is_active=True,
            )
            session.add(cfg)
            await session.commit()
            cfg_id = cfg.id
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg_id),
            "secret": "legacy",
            "token": TOKEN_A,
        }
        from app.integrations.telegram.client import TelegramApiError

        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.disconnect(agent_id)
        assert state.status == "not_connected"
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        assert await _config(session_factory, agent_id) is None

    async def test_legacy_unreadable_disconnect_deletes_row_without_telegram_call(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            session.add(
                TelegramBotConfig(
                    id=uuid4(),
                    customer_id=user.customer_id,
                    agent_id=agent_id,
                    bot_token_encrypted=b"broken-legacy",
                    bot_telegram_id=None,
                    webhook_secret_token="legacy",
                    webhook_status="legacy_unverified",
                    is_active=True,
                )
            )
            await session.commit()
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.disconnect(agent_id)
        assert state.status == "not_connected"
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        assert await _config(session_factory, agent_id) is None

    async def test_reply_with_chat_rolls_back_business_data_on_lost_lease(
        self, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            provider = await LlmProviderConfigService(session, user.customer_id).create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="sk-test-key",
                )
            )
            agent_row = await session.get(Agent, agent_id)
            assert agent_row is not None
            agent_row.provider_config_id = provider.id
            await session.commit()
        FakeLLMProvider.calls = 0
        FakeLLMProvider.need_escalation = True
        monkeypatch.setattr(
            "app.services.agent.create_llm_provider",
            lambda provider_type, config: FakeLLMProvider(),
        )

        async def lost_lease(_response):
            raise RuntimeError("telegram_update_lease_lost")

        try:
            async with session_factory() as session:
                chat = ChatService(session, user.customer_id)
                service = AgentService(
                    session,
                    user.customer_id,
                    chat_service=chat,
                    before_commit_answer=lost_lease,
                )
                with pytest.raises(RuntimeError):
                    await service.reply_with_chat(
                        agent_id=agent_id,
                        message="Привет",
                        lead_external_id="777:555",
                        platform="telegram",
                        lead_name="Client",
                    )
        finally:
            FakeLLMProvider.need_escalation = False

        async with session_factory() as session:
            for model in (Lead, Dialog, DialogMessage, EscalationEvent):
                rows = (
                    (
                        await session.execute(
                            select(model).where(model.customer_id == user.customer_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                assert rows == [], model.__name__

    async def test_manager_reply_plan_survives_failed_send_and_retry_completes_once(
        self, session_factory, monkeypatch
    ):
        async with session_factory() as session:
            tenant = CustomerAccount(id=uuid4(), name=f"Tenant {uuid4()}")
            manager = User(
                id=uuid4(),
                customer_id=tenant.id,
                email=f"m-{uuid4()}@test.com",
                password_hash="hash",
                role="manager",
                status="active",
                telegram_user_id=777,
            )
            agent = Agent(id=uuid4(), customer_id=tenant.id, name="Manager Agent")
            session.add_all([tenant, manager, agent])
            await session.flush()
            await session.commit()
            user = manager
            agent_id = agent.id
            tenant_id = tenant.id

        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        async with session_factory() as session:
            chat = ChatService(session, tenant_id)
            lead = await chat.get_or_create_lead(
                external_id="888:999", platform="telegram", name="Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent_id, lead_id=lead.id, platform="telegram"
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="Нужен менеджер"
            )
            escalation = await EscalationService(session, tenant_id).create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent_id,
                reason="help",
            )
            await session.commit()
            escalation_id, dialog_id = escalation.id, dialog.id

        FakeSender.calls = []
        FakeSender.fail_first = True
        monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory, cfg.id, cfg.webhook_secret_token, update_id=900
            )
        assert FakeSender.calls[0][1] == 999
        assert FakeSender.calls[0][3] is False
        async with session_factory() as session:
            esc = await session.get(EscalationEvent, escalation_id)
            assert esc is not None and esc.status == "open"
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 900,
                    )
                )
            ).scalar_one()
            assert processed.status == "failed"
            assert processed.delivery_kind == "manager"
            assert processed.manager_escalation_id == escalation_id
            assert processed.response_text is not None

        FakeSender.fail_first = False
        result = await _post_webhook(
            session_factory, cfg.id, cfg.webhook_secret_token, update_id=900
        )
        assert result.status == "ok"
        async with session_factory() as session:
            esc = await session.get(EscalationEvent, escalation_id)
            assert esc is not None and esc.status == "resolved"
            messages = (
                (
                    await session.execute(
                        select(DialogMessage).where(
                            DialogMessage.dialog_id == dialog_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert sorted(m.role for m in messages) == ["assistant", "user"]
            manager_messages = [m for m in messages if m.role == "assistant"]
            assert len(manager_messages) == 1
            assert manager_messages[0].content == "Привет"
            assert manager_messages[0].message_metadata.get("source") == "telegram"
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 900,
                    )
                )
            ).scalar_one()
            assert processed.status == "delivered"
            assert processed.response_text is None

        calls_before = len(FakeSender.calls)
        dup = await _post_webhook(
            session_factory, cfg.id, cfg.webhook_secret_token, update_id=900
        )
        assert dup.status == "ok"
        assert len(FakeSender.calls) == calls_before
