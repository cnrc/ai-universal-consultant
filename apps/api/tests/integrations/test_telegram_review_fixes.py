"""Регрессии повторного ревью Telegram-подключения (9 пунктов).

Покрывают:
1. межтенантную защиту legacy deleteWebhook (disconnect/agent/org/replace/reconcile/URL);
2. обработку pending-секрета нового бота у неактивного legacy;
3. отмену/замену зависшего pending и подключение C;
4. нерасшифровываемый сохранённый ответ без повторных бизнес-операций;
5. согласованность удаления организации при сбое снятия webhook;
7. operation_id для конкурентного reconnect одного бота;
8. ошибки служебных ответов менеджеру не подтверждаются как delivered;
9. история диалога при эскалации совпадает с отправленным ответом.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional, cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.routers.telegram import telegram_webhook
from app.core.crypto import decrypt_value, encrypt_value
from app.integrations.telegram.client import TelegramApiError
from app.models.chat import Dialog, DialogMessage
from app.models.orders import EscalationEvent
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import (
    TelegramBotConfig,
    TelegramProcessedUpdate,
    TelegramWebhookRemoval,
)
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
from app.services.telegram import (
    TelegramDeliveryError,
    _ESCALATION_HANDOFF_ANSWER,
)
from app.services.telegram_connection import (
    TelegramConnectionError,
    TelegramConnectionService,
    retry_pending_webhook_removals,
)
from app.services.telegram_updates import decode_update_response_text
from tests.integrations.telegram_fake import (
    BOT_A,
    BOT_B,
    BOT_C,
    TOKEN_A,
    TOKEN_A2,
    TOKEN_B,
    TOKEN_C,
    FakeTelegram,
    expected_webhook_url,
    install_fake_telegram,
)

pytestmark = pytest.mark.integration

MANAGER_TELEGRAM_ID = 900001
MANAGER_CHAT_ID = 900002
CLIENT_ID, CLIENT_CHAT = 700001, 800001


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    return install_fake_telegram(monkeypatch)


async def _seed_tenant(
    session_factory,
    *,
    agents: int = 1,
    manager: bool = False,
    telegram_user_id: Optional[int] = None,
):
    async with session_factory() as session:
        tenant = CustomerAccount(id=uuid4(), name=f"Tenant {uuid4()}")
        user = User(
            id=uuid4(),
            customer_id=tenant.id,
            email=f"u-{uuid4()}@test.com",
            password_hash="hash",
            role="admin",
            status="active",
        )
        session.add_all([tenant, user])
        if manager:
            manager_user = User(
                id=uuid4(),
                customer_id=tenant.id,
                email=f"m-{uuid4()}@test.com",
                password_hash="hash",
                role="manager",
                status="active",
                telegram_user_id=telegram_user_id or MANAGER_TELEGRAM_ID,
            )
            session.add(manager_user)
        await session.flush()
        agent_ids = []
        for i in range(agents):
            aid = uuid4()
            session.add(Agent(id=aid, customer_id=tenant.id, name=f"Agent {i}"))
            agent_ids.append(aid)
        await session.commit()
        if manager:
            return user, agent_ids
        return user, agent_ids


async def _config(session_factory, agent_id) -> Optional[TelegramBotConfig]:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        return cast(TelegramBotConfig | None, result.scalar_one_or_none())


async def _connect(session_factory, user, agent_id, token=TOKEN_A, operation_id=None):
    async with session_factory() as session:
        service = TelegramConnectionService(session, user.customer_id, user)
        return await service.connect(agent_id, token, operation_id=operation_id)


async def _add_legacy(
    session_factory,
    *,
    user,
    agent_id,
    token=TOKEN_A,
    is_active=True,
    pending_token=None,
    pending_secret=None,
    pending_operation=None,
    bot_telegram_id=None,
    webhook_status="legacy_unverified",
    webhook_secret="legacy-secret",
):
    async with session_factory() as session:
        row = TelegramBotConfig(
            id=uuid4(),
            customer_id=user.customer_id,
            agent_id=agent_id,
            bot_token_encrypted=encrypt_value(token),
            bot_telegram_id=bot_telegram_id,
            webhook_secret_token=webhook_secret,
            webhook_status=webhook_status,
            is_active=is_active,
            pending_bot_token_encrypted=(
                encrypt_value(pending_token) if pending_token else None
            ),
            pending_bot_telegram_id=(
                BOT_B.bot_id if pending_token == TOKEN_B else None
            ),
            pending_bot_username=BOT_B.username if pending_token else None,
            pending_bot_first_name=BOT_B.first_name if pending_token else None,
            pending_webhook_secret_token=pending_secret,
            pending_operation=pending_operation,
            pending_started_at=(
                datetime.now(timezone.utc) if pending_operation else None
            ),
        )
        session.add(row)
        await session.commit()
        return row.id


def _payload(
    update_id: int,
    *,
    text: str = "привет",
    from_id: int = CLIENT_ID,
    chat_id: int = CLIENT_CHAT,
) -> TelegramUpdate:
    return TelegramUpdate(
        update_id=update_id,
        message=TelegramMessage(
            message_id=1,
            **{"from": TelegramUser(id=from_id, first_name="User")},
            chat=TelegramChat(id=chat_id, type="private"),
            date=0,
            text=text,
        ),
    )


async def _post_webhook(
    session_factory,
    config_id,
    secret: str,
    update_id: int,
    *,
    text: str = "привет",
    from_id: int = CLIENT_ID,
    chat_id: int = CLIENT_CHAT,
):
    async with session_factory() as session:
        return await telegram_webhook(
            bot_id=config_id,
            payload=_payload(update_id, text=text, from_id=from_id, chat_id=chat_id),
            db=session,
            x_telegram_bot_api_secret_token=secret,
        )


async def _setup_llm_agent(session_factory, user, agent_id):
    async with session_factory() as session:
        provider = await LlmProviderConfigService(session, user.customer_id).create(
            LlmProviderConfigCreate(
                provider_type="timeweb",
                model_name="deepseek/deepseek-v4-flash",
                api_key_plaintext="sk-test-key",
            )
        )
        agent = await session.get(Agent, agent_id)
        assert agent is not None
        agent.provider_config_id = provider.id
        await session.commit()


class FakeSender:
    calls: list[tuple[str, int, str, bool]] = []
    fail_first: bool = False
    fail_chats: set[int] = set()
    fail_text_contains: Optional[str] = None
    failed_once: set[tuple[int, str]] = set()

    def __init__(self, token: str) -> None:
        self._token = token

    @classmethod
    def reset(cls) -> None:
        cls.calls = []
        cls.fail_first = False
        cls.fail_chats = set()
        cls.fail_text_contains = None
        cls.failed_once = set()

    async def send_message(self, chat_id: int, text: str) -> bool:
        should_fail = False
        if FakeSender.fail_first and not FakeSender.calls:
            should_fail = True
        if chat_id in FakeSender.fail_chats:
            should_fail = True
        if (
            FakeSender.fail_text_contains
            and FakeSender.fail_text_contains in text
            and (chat_id, "once") not in FakeSender.failed_once
        ):
            should_fail = True
            FakeSender.failed_once.add((chat_id, "once"))
        FakeSender.calls.append((self._token, chat_id, text, not should_fail))
        return not should_fail

    async def close(self) -> None:
        pass


class FakeLLMProvider:
    calls: int = 0
    need_escalation: bool = False
    answer: str = "Ответ агента"

    async def generate(self, messages, budget=None):
        FakeLLMProvider.calls += 1
        return json.dumps(
            {
                "answer": FakeLLMProvider.answer,
                "intent": "other",
                "need_escalation": FakeLLMProvider.need_escalation,
                "confidence": 0.9,
                "suggested_order_items": [],
            },
            ensure_ascii=False,
        )


@pytest.fixture
def fake_sender(monkeypatch):
    FakeSender.reset()
    FakeLLMProvider.calls = 0
    FakeLLMProvider.need_escalation = False
    FakeLLMProvider.answer = "Ответ агента"
    monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
    return FakeSender


def _install_fake_llm(monkeypatch):
    monkeypatch.setattr(
        "app.services.agent.create_llm_provider",
        lambda provider_type, config: FakeLLMProvider(),
    )


# ---------------------------------------------------------------------------
# 1. Межтенантная защита legacy deleteWebhook
# ---------------------------------------------------------------------------


class TestLegacyWebhookTenantSafety:
    async def _legacy_and_foreign_owner(self, session_factory):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        legacy_id = await _add_legacy(session_factory, user=user_a, agent_id=agent_a)
        state_b = await _connect(session_factory, user_b, agent_b)
        assert state_b.status == "active"
        cfg_b = await _config(session_factory, agent_b)
        assert cfg_b is not None
        expected_b = FakeTelegram.webhooks[BOT_A.bot_id].copy()
        assert expected_b["url"] == expected_webhook_url(cfg_b.id)
        FakeTelegram.calls = []
        return user_a, agent_a, legacy_id, user_b, agent_b, cfg_b, expected_b

    async def test_legacy_disconnect_does_not_delete_foreign_webhook(
        self, session_factory
    ):
        user_a, agent_a, legacy_id, _ub, _ab, _cfg_b, expected_b = (
            await self._legacy_and_foreign_owner(session_factory)
        )
        async with session_factory() as session:
            service = TelegramConnectionService(session, user_a.customer_id, user_a)
            state = await service.disconnect(agent_a)
        assert state.status == "not_connected"
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == expected_b
        assert await _config(session_factory, agent_a) is None

    async def test_legacy_agent_delete_does_not_delete_foreign_webhook(
        self, session_factory
    ):
        user_a, agent_a, _legacy_id, _ub, _ab, _cfg_b, expected_b = (
            await self._legacy_and_foreign_owner(session_factory)
        )
        async with session_factory() as session:
            service = AgentService(session, user_a.customer_id)
            assert await service.delete(agent_a) is True
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == expected_b

    async def test_legacy_org_delete_does_not_delete_foreign_webhook(
        self, session_factory
    ):
        user_a, _agent_a, _legacy_id, _ub, _ab, _cfg_b, expected_b = (
            await self._legacy_and_foreign_owner(session_factory)
        )
        async with session_factory() as session:
            service = CustomerAccountService(session)
            assert await service.delete(user_a.customer_id) is True
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == expected_b

    async def test_legacy_replace_does_not_delete_foreign_webhook(
        self, session_factory
    ):
        user_a, agent_a, _legacy_id, _ub, _ab, _cfg_b, expected_b = (
            await self._legacy_and_foreign_owner(session_factory)
        )
        state = await _connect(session_factory, user_a, agent_a, TOKEN_C)
        assert state.status == "active"
        assert state.bot is not None and state.bot.bot_id == BOT_C.bot_id
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == expected_b
        cfg_a = await _config(session_factory, agent_a)
        assert cfg_a is not None
        assert FakeTelegram.webhooks[BOT_C.bot_id]["url"] == expected_webhook_url(
            cfg_a.id
        )
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert jobs == []

    async def test_legacy_pending_reconcile_does_not_delete_foreign_webhook(
        self, session_factory
    ):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        await _add_legacy(
            session_factory,
            user=user_a,
            agent_id=agent_a,
            pending_token=TOKEN_B,
            pending_secret="pending-b",
            pending_operation="replace",
        )
        state_b = await _connect(session_factory, user_b, agent_b, TOKEN_A)
        assert state_b.status == "active"
        cfg_b = await _config(session_factory, agent_b)
        assert cfg_b is not None
        expected_b = FakeTelegram.webhooks[BOT_A.bot_id].copy()
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user_a.customer_id, user_a)
            state = await service.verify_webhook(agent_a)
        assert state.status == "active"
        assert state.bot is not None and state.bot.bot_id == BOT_B.bot_id
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == expected_b
        cfg_a = await _config(session_factory, agent_a)
        assert cfg_a is not None and cfg_a.bot_telegram_id == BOT_B.bot_id

    async def test_legacy_delete_skips_foreign_webhook_url(self, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        legacy_id = await _add_legacy(session_factory, user=user, agent_id=agent_id)
        foreign_url = "https://app.example.com/api/v1/telegram/webhook/" + str(uuid4())
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": foreign_url,
            "secret": "foreign",
            "token": TOKEN_A,
        }
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.disconnect(agent_id)
        assert state.status == "not_connected"
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id]["url"] == foreign_url
        assert legacy_id is not None


# ---------------------------------------------------------------------------
# 2. Pending-секрет нового бота у неактивного legacy
# ---------------------------------------------------------------------------


class TestPendingWebhookAtInactiveLegacy:
    async def test_inactive_legacy_pending_webhook_processes_update(
        self, session_factory, fake_sender, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _setup_llm_agent(session_factory, user, agent_id)
        legacy_id = await _add_legacy(
            session_factory,
            user=user,
            agent_id=agent_id,
            is_active=False,
            pending_token=TOKEN_B,
            pending_secret="pending-b-secret",
            pending_operation="replace",
        )
        _install_fake_llm(monkeypatch)

        result = await _post_webhook(
            session_factory,
            legacy_id,
            "pending-b-secret",
            update_id=401,
        )
        assert result.status == "ok"
        assert FakeLLMProvider.calls == 1
        assert len(FakeSender.calls) == 1
        assert FakeSender.calls[0][0] == TOKEN_B
        assert FakeSender.calls[0][1] == CLIENT_CHAT
        assert FakeSender.calls[0][2] == "Ответ агента"
        assert FakeSender.calls[0][3] is True

        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_B.bot_id,
                        TelegramProcessedUpdate.update_id == 401,
                    )
                )
            ).scalar_one()
            assert processed.status == "delivered"
            assert processed.response_text is None


# ---------------------------------------------------------------------------
# 3. Отмена/замена зависшего pending
# ---------------------------------------------------------------------------


class TestPendingCancelAndSupersede:
    async def _active_with_stuck_pending_b(self, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id, TOKEN_A)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        FakeTelegram.set_webhook_apply_then_errors[TOKEN_B] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        await _connect(session_factory, user, agent_id, TOKEN_B)
        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_B, None)
        # B мог быть применён (ответ потерян), а последующие попытки Telegram
        # окончательно отклоняет.
        FakeTelegram.set_webhook_errors[TOKEN_B] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        assert cfg.is_active is True
        assert cfg.bot_telegram_id == BOT_A.bot_id
        assert cfg.pending_operation == "replace"
        assert cfg.pending_bot_telegram_id == BOT_B.bot_id
        assert cfg.webhook_secret_token == old_secret
        return user, agent_id, cfg.id, old_secret

    async def test_cancel_pending_keeps_active_bot_and_cleans_pending_webhook(
        self, session_factory
    ):
        user, agent_id, cfg_id, old_secret = await self._active_with_stuck_pending_b(
            session_factory
        )
        assert BOT_A.bot_id in FakeTelegram.webhooks
        assert BOT_B.bot_id in FakeTelegram.webhooks
        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.cancel_pending(agent_id)
        assert state.status == "active"
        assert state.bot is not None and state.bot.bot_id == BOT_A.bot_id
        assert state.webhook.cleanup_pending is True
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        assert cfg.bot_telegram_id == BOT_A.bot_id
        assert cfg.is_active is True
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert cfg.webhook_secret_token == old_secret
        assert cfg.pending_operation is None
        assert cfg.pending_bot_token_encrypted is None
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert len(jobs) == 1
            assert jobs[0].bot_telegram_id == BOT_B.bot_id
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        assert BOT_A.bot_id in FakeTelegram.webhooks
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret

    async def test_connect_c_supersedes_stuck_pending_and_keeps_a_until_confirm(
        self, session_factory
    ):
        user, agent_id, _cfg_id, old_secret = await self._active_with_stuck_pending_b(
            session_factory
        )
        # Подключение C сначала отклоняется Telegram: A должен остаться рабочим.
        FakeTelegram.set_webhook_errors[TOKEN_C] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.connect(agent_id, TOKEN_C)
        assert exc.value.code == "webhook_rejected"
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        assert cfg.is_active is True
        assert cfg.bot_telegram_id == BOT_A.bot_id
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert cfg.webhook_secret_token == old_secret
        assert cfg.pending_operation is None
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret
        async with session_factory() as session:
            jobs = (
                (await session.execute(select(TelegramWebhookRemoval))).scalars().all()
            )
            assert len(jobs) == 1
            assert jobs[0].bot_telegram_id == BOT_B.bot_id

        # Успешное подключение C: во время setWebhook(C) в БД ещё активен A.
        FakeTelegram.set_webhook_errors.pop(TOKEN_C, None)
        during_c: list[dict] = []

        async def observe(token, url, secret):
            if token != TOKEN_C:
                return
            async with session_factory() as session:
                row = await session.get(TelegramBotConfig, _cfg_id)
                assert row is not None
                during_c.append(
                    {
                        "bot_telegram_id": row.bot_telegram_id,
                        "is_active": row.is_active,
                        "active_token": decrypt_value(row.bot_token_encrypted),
                        "active_secret": row.webhook_secret_token,
                        "pending_bot": row.pending_bot_telegram_id,
                    }
                )

        FakeTelegram.on_set_webhook = observe
        try:
            state = await _connect(session_factory, user, agent_id, TOKEN_C)
        finally:
            FakeTelegram.on_set_webhook = None
        assert state.status == "active"
        assert state.bot is not None and state.bot.bot_id == BOT_C.bot_id
        assert during_c == [
            {
                "bot_telegram_id": BOT_A.bot_id,
                "is_active": True,
                "active_token": TOKEN_A,
                "active_secret": old_secret,
                "pending_bot": BOT_C.bot_id,
            }
        ]
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_C.bot_id in FakeTelegram.webhooks
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed >= 1
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        assert BOT_C.bot_id in FakeTelegram.webhooks

    async def test_cancel_reconnect_restores_old_webhook_secret(self, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id, TOKEN_A)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A2] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        await _connect(session_factory, user, agent_id, TOKEN_A2)
        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A2, None)
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] != old_secret
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.cancel_pending(agent_id)
        assert state.status == "active"
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert cfg.webhook_secret_token == old_secret
        assert cfg.pending_operation is None
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == old_secret

    async def test_cancel_reconnect_with_revoked_old_token_marks_error_and_unblocks(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _connect(session_factory, user, agent_id, TOKEN_A)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A2] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        await _connect(session_factory, user, agent_id, TOKEN_A2)
        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A2, None)
        FakeTelegram.invalid_tokens.add(TOKEN_A)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.cancel_pending(agent_id)
        assert state.status == "webhook_error"
        assert state.pending_operation is None
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        # Старые credentials не удалены молча; понятное состояние ошибки.
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert cfg.pending_operation is None
        assert cfg.webhook_status == "error"
        assert cfg.is_active is False
        assert cfg.last_operation_error
        # Новый токен можно подключить без блокировки отменённым pending.
        state_b = await _connect(session_factory, user, agent_id, TOKEN_B)
        assert state_b.status == "active"
        assert state_b.bot is not None and state_b.bot.bot_id == BOT_B.bot_id


# ---------------------------------------------------------------------------
# 4. Ошибка расшифровки сохранённого ответа
# ---------------------------------------------------------------------------


class TestUnreadableStoredResponse:
    async def test_unreadable_response_does_not_rerun_business_operations(
        self, session_factory, fake_sender, monkeypatch
    ):
        import app.services.telegram_updates as telegram_updates

        user, (agent_id,) = await _seed_tenant(session_factory)
        await _setup_llm_agent(session_factory, user, agent_id)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        _install_fake_llm(monkeypatch)
        FakeSender.fail_first = True

        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=501,
            )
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
            assert processed.status == "failed"
            saved_cipher = processed.response_text
            assert saved_cipher is not None and saved_cipher.startswith("enc:v1:")
            dialog = (
                await session.execute(select(Dialog).where(Dialog.agent_id == agent_id))
            ).scalar_one()
            messages = (
                (
                    await session.execute(
                        select(DialogMessage).where(
                            DialogMessage.dialog_id == dialog.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert sorted(m.role for m in messages) == ["assistant", "user"]

        # Ключ временно недоступен: повторный webhook -> 503, запись не меняется.
        original_decrypt = telegram_updates.decrypt_value

        def broken_decrypt(_raw: bytes) -> str:
            raise ValueError("key unavailable")

        monkeypatch.setattr(telegram_updates, "decrypt_value", broken_decrypt)
        with pytest.raises(HTTPException) as exc:
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=501,
            )
        assert exc.value.status_code == 503
        assert FakeLLMProvider.calls == 1
        assert len(FakeSender.calls) == 1
        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 501,
                    )
                )
            ).scalar_one()
            assert processed.status == "failed"
            assert processed.response_text == saved_cipher
            dialog = (
                await session.execute(select(Dialog).where(Dialog.agent_id == agent_id))
            ).scalar_one()
            messages = (
                (
                    await session.execute(
                        select(DialogMessage).where(
                            DialogMessage.dialog_id == dialog.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(messages) == 2
            assert sorted(m.role for m in messages) == ["assistant", "user"]

        # Ключ восстановлен: доставляется ровно сохранённый ответ, без агента.
        monkeypatch.setattr(telegram_updates, "decrypt_value", original_decrypt)
        FakeSender.fail_first = False
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=501,
        )
        assert result.status == "ok"
        assert FakeLLMProvider.calls == 1
        assert len(FakeSender.calls) == 2
        assert FakeSender.calls[1][3] is True
        assert FakeSender.calls[1][2] == "Ответ агента"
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
            assert processed.response_text is None
            all_messages = (
                (await session.execute(select(DialogMessage))).scalars().all()
            )
            assert len(all_messages) == 2
            assert decode_update_response_text(saved_cipher) == "Ответ агента"


# ---------------------------------------------------------------------------
# 5. Удаление организации: явное управляемое состояние при сбое восстановления
# ---------------------------------------------------------------------------


class TestOrganizationDeleteRestoreFailure:
    async def test_failed_restore_records_explicit_error_state(self, session_factory):
        user, (agent_a, agent_b) = await _seed_tenant(session_factory, agents=2)
        await _connect(session_factory, user, agent_a, TOKEN_A)
        await _connect(session_factory, user, agent_b, TOKEN_B)
        FakeTelegram.delete_errors[TOKEN_B] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        FakeTelegram.set_webhook_errors[TOKEN_A] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        async with session_factory() as session:
            service = CustomerAccountService(session)
            with pytest.raises(Exception) as exc:
                await service.delete(user.customer_id)
        assert (
            "502" in str(getattr(exc.value, "status_code", ""))
            or getattr(exc.value, "status_code", None) == 502
        )
        async with session_factory() as session:
            assert await session.get(CustomerAccount, user.customer_id) is not None
        cfg_a = await _config(session_factory, agent_a)
        cfg_b = await _config(session_factory, agent_b)
        assert cfg_a is not None and cfg_b is not None
        assert cfg_a.webhook_status == "error"
        assert cfg_a.is_active is False
        assert cfg_a.webhook_last_error
        assert "восстановить webhook" in (cfg_a.webhook_last_error or "")
        assert cfg_b.webhook_status == "configured"
        assert cfg_b.is_active is True
        assert BOT_B.bot_id in FakeTelegram.webhooks


# ---------------------------------------------------------------------------
# 7. Backend operation_id для конкурентного reconnect
# ---------------------------------------------------------------------------


class TestConnectionOperationId:
    async def test_concurrent_same_bot_reconnect_has_distinct_operation_ids(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        state0 = await _connect(
            session_factory, user, agent_id, TOKEN_A, operation_id="op-admin0"
        )
        assert state0.connection_operation_id == "op-admin0"

        # Администратор 1: reconnect A токеном T2, ответ потерян.
        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A2] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        state1 = await _connect(
            session_factory, user, agent_id, TOKEN_A2, operation_id="op-admin1"
        )
        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A2, None)
        assert state1.status == "pending"
        assert state1.pending_operation == "reconnect"
        assert state1.connection_operation_id == "op-admin0"

        # Администратор 2: reconnect A токеном T1 (другим), успешно.
        state2 = await _connect(
            session_factory, user, agent_id, TOKEN_A, operation_id="op-admin2"
        )
        assert state2.status == "active"
        assert state2.bot is not None and state2.bot.bot_id == BOT_A.bot_id
        assert state2.connection_operation_id == "op-admin2"
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None
        assert cfg.connection_operation_id == "op-admin2"
        assert cfg.pending_connection_operation_id is None
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A


# ---------------------------------------------------------------------------
# 8. Ошибки служебных ответов менеджеру не считаются delivered
# ---------------------------------------------------------------------------


class TestManagerNoticeDelivery:
    async def _manager_bot(self, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory, manager=True)
        await _connect(session_factory, user, agent_id, TOKEN_A)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        return user, agent_id, cfg

    async def test_no_escalations_failure_not_delivered_and_retried(
        self, session_factory, fake_sender
    ):
        _user, _agent_id, cfg = await self._manager_bot(session_factory)
        FakeSender.fail_chats.add(MANAGER_CHAT_ID)
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=601,
                text="ответ менеджера",
                from_id=MANAGER_TELEGRAM_ID,
                chat_id=MANAGER_CHAT_ID,
            )
        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 601,
                    )
                )
            ).scalar_one()
            assert processed.status == "failed"
            assert processed.delivery_kind == "manager_notice"
            assert (
                decode_update_response_text(processed.response_text)
                == " Нет активных эскалаций."
            )
        FakeSender.fail_chats.discard(MANAGER_CHAT_ID)
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=601,
            text="ответ менеджера",
            from_id=MANAGER_TELEGRAM_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        assert len(FakeSender.calls) == 2
        assert FakeSender.calls[1][3] is True
        assert FakeSender.calls[1][1] == MANAGER_CHAT_ID
        assert FakeSender.calls[1][2] == " Нет активных эскалаций."

    async def _create_escalation(
        self,
        session_factory,
        *,
        tenant_id,
        agent_id,
        external_id="700001:800001",
        platform="telegram",
    ):
        async with session_factory() as session:
            chat = ChatService(session, tenant_id)
            lead = await chat.get_or_create_lead(
                external_id=external_id, platform=platform, name="Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent_id, lead_id=lead.id, platform=platform
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="нужен менеджер"
            )
            escalation = await EscalationService(session, tenant_id).create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent_id,
                reason="help",
            )
            await session.commit()
            return escalation.id, dialog.id, lead.id

    async def test_client_not_found_failure_retried(
        self, session_factory, fake_sender, monkeypatch
    ):
        user, agent_id, cfg = await self._manager_bot(session_factory)
        await self._create_escalation(
            session_factory, tenant_id=user.customer_id, agent_id=agent_id
        )

        async def no_lead(self, lead_id):
            return None

        monkeypatch.setattr(ChatService, "get_lead", no_lead)
        FakeSender.fail_chats.add(MANAGER_CHAT_ID)
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=602,
                text="ответ",
                from_id=MANAGER_TELEGRAM_ID,
                chat_id=MANAGER_CHAT_ID,
            )
        FakeSender.fail_chats.discard(MANAGER_CHAT_ID)
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=602,
            text="ответ",
            from_id=MANAGER_TELEGRAM_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        assert FakeSender.calls[-1][3] is True
        assert FakeSender.calls[-1][2] == " Клиент не найден."

    async def test_wrong_channel_failure_retried(self, session_factory, fake_sender):
        user, agent_id, cfg = await self._manager_bot(session_factory)
        await self._create_escalation(
            session_factory,
            tenant_id=user.customer_id,
            agent_id=agent_id,
            external_id="visitor-1",
            platform="widget",
        )
        FakeSender.fail_chats.add(MANAGER_CHAT_ID)
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=603,
                text="ответ",
                from_id=MANAGER_TELEGRAM_ID,
                chat_id=MANAGER_CHAT_ID,
            )
        FakeSender.fail_chats.discard(MANAGER_CHAT_ID)
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=603,
            text="ответ",
            from_id=MANAGER_TELEGRAM_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        assert FakeSender.calls[-1][3] is True
        assert "другой канал" in FakeSender.calls[-1][2]

    async def test_bad_client_chat_failure_retried(self, session_factory, fake_sender):
        user, agent_id, cfg = await self._manager_bot(session_factory)
        await self._create_escalation(
            session_factory,
            tenant_id=user.customer_id,
            agent_id=agent_id,
            external_id="no-chat-id",
            platform="telegram",
        )
        FakeSender.fail_chats.add(MANAGER_CHAT_ID)
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=604,
                text="ответ",
                from_id=MANAGER_TELEGRAM_ID,
                chat_id=MANAGER_CHAT_ID,
            )
        FakeSender.fail_chats.discard(MANAGER_CHAT_ID)
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=604,
            text="ответ",
            from_id=MANAGER_TELEGRAM_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        assert FakeSender.calls[-1][3] is True
        assert "чат клиента" in FakeSender.calls[-1][2]

    async def test_confirmation_failure_not_delivered_and_retried_without_duplicate_client_reply(
        self, session_factory, fake_sender
    ):
        user, agent_id, cfg = await self._manager_bot(session_factory)
        escalation_id, dialog_id, _lead_id = await self._create_escalation(
            session_factory,
            tenant_id=user.customer_id,
            agent_id=agent_id,
        )
        FakeSender.fail_text_contains = " Ответ отправлен клиенту."
        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=605,
                text="ответ менеджера",
                from_id=MANAGER_TELEGRAM_ID,
                chat_id=MANAGER_CHAT_ID,
            )
        # Клиенту отправлено один раз, подтверждение менеджеру — не доставлено.
        assert sum(1 for c in FakeSender.calls if c[1] == CLIENT_CHAT) == 1
        assert sum(1 for c in FakeSender.calls if c[1] == MANAGER_CHAT_ID) == 1
        async with session_factory() as session:
            esc = await session.get(EscalationEvent, escalation_id)
            assert esc is not None and esc.status == "resolved"
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 605,
                    )
                )
            ).scalar_one()
            assert processed.status == "failed"
            assert processed.delivery_kind == "manager_notice"
            assert (
                decode_update_response_text(processed.response_text)
                == " Ответ отправлен клиенту."
            )
        FakeSender.fail_text_contains = None
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=605,
            text="ответ менеджера",
            from_id=MANAGER_TELEGRAM_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        # Повтор не отправил ответ клиенту заново и не продублировал историю.
        assert sum(1 for c in FakeSender.calls if c[1] == CLIENT_CHAT) == 1
        assert sum(1 for c in FakeSender.calls if c[1] == MANAGER_CHAT_ID) == 2
        assert FakeSender.calls[-1][3] is True
        assert FakeSender.calls[-1][2] == " Ответ отправлен клиенту."
        async with session_factory() as session:
            messages = (
                (
                    await session.execute(
                        select(DialogMessage).where(
                            DialogMessage.dialog_id == dialog_id,
                            DialogMessage.role == "assistant",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(messages) == 1


# ---------------------------------------------------------------------------
# 9. История диалога при эскалации совпадает с отправленным ответом
# ---------------------------------------------------------------------------


class TestEscalationHistoryConsistency:
    async def test_history_saved_response_and_sent_message_match_handoff(
        self, session_factory, fake_sender, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        await _setup_llm_agent(session_factory, user, agent_id)
        await _connect(session_factory, user, agent_id)
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg.webhook_secret_token
        FakeLLMProvider.need_escalation = True
        _install_fake_llm(monkeypatch)
        FakeSender.fail_first = True

        with pytest.raises(TelegramDeliveryError):
            await _post_webhook(
                session_factory,
                cfg.id,
                cfg.webhook_secret_token,
                update_id=701,
            )
        async with session_factory() as session:
            processed = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.telegram_bot_id == BOT_A.bot_id,
                        TelegramProcessedUpdate.update_id == 701,
                    )
                )
            ).scalar_one()
            assert (
                decode_update_response_text(processed.response_text)
                == _ESCALATION_HANDOFF_ANSWER
            )
            dialog = (
                await session.execute(select(Dialog).where(Dialog.agent_id == agent_id))
            ).scalar_one()
            assistant_messages = (
                (
                    await session.execute(
                        select(DialogMessage).where(
                            DialogMessage.dialog_id == dialog.id,
                            DialogMessage.role == "assistant",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(assistant_messages) == 1
            assert assistant_messages[0].content == _ESCALATION_HANDOFF_ANSWER
            escalations = (
                (
                    await session.execute(
                        select(EscalationEvent).where(
                            EscalationEvent.agent_id == agent_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(escalations) == 1

        FakeSender.fail_first = False
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=701,
        )
        assert result.status == "ok"
        assert FakeSender.calls[-1][3] is True
        assert FakeSender.calls[-1][2] == _ESCALATION_HANDOFF_ANSWER
        assert FakeLLMProvider.calls == 1
