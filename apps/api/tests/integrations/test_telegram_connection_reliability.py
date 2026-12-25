"""Надёжность подключения Telegram-бота: legacy, замена, проверка, отключение.

Проверяем фактическое состояние БД и stateful FakeTelegram (webhooks по
реальному bot_id), а не только факт вызова методов.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.crypto import decrypt_value, encrypt_value
from app.core.security import create_access_token
from app.integrations.telegram.client import TelegramApiError
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import (
    TelegramBotConfig,
    TelegramProcessedUpdate,
    TelegramWebhookRemoval,
)
from app.services.telegram import TelegramService
from app.services.telegram_connection import (
    TelegramConnectionError,
    TelegramConnectionService,
    retry_pending_webhook_removals,
)
from app.services.telegram_recovery import recover_legacy_telegram_connections
from tests.integrations.telegram_fake import (
    BOT_A,
    BOT_B,
    TOKEN_A,
    TOKEN_A2,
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


@pytest.fixture
def client(api_client: TestClient) -> TestClient:
    return api_client


def _headers(user: User, tenant_id=None) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id is not None:
        headers["X-Tenant-ID"] = str(tenant_id)
    return headers


async def _create_org(session_factory, name: str | None = None) -> CustomerAccount:
    async with session_factory() as session:
        org = CustomerAccount(id=uuid4(), name=name or f"Org {uuid4()}")
        session.add(org)
        await session.commit()
        await session.refresh(org)
        return org


async def _seed_tenant(
    session_factory, *, role: str = "admin", agents: int = 1, org_id=None
):
    async with session_factory() as session:
        tenant = CustomerAccount(id=org_id or uuid4(), name=f"Tenant {uuid4()}")
        user = User(
            id=uuid4(),
            customer_id=tenant.id,
            email=f"u-{uuid4()}@test.com",
            password_hash="hash",
            role=role,
        )
        session.add_all([tenant, user])
        await session.flush()
        agent_ids = []
        for i in range(agents):
            agent = Agent(
                id=uuid4(), customer_id=tenant.id, name=f"Agent {uuid4()}-{i}"
            )
            session.add(agent)
            agent_ids.append(agent.id)
        await session.commit()
        return user, agent_ids


def _url(agent_id, suffix: str = "connection") -> str:
    return f"/api/v1/telegram/agents/{agent_id}/{suffix}"


async def _db_config(session_factory, agent_id) -> TelegramBotConfig | None:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        return cast(TelegramBotConfig | None, result.scalar_one_or_none())


async def _removal_jobs(session_factory) -> list[TelegramWebhookRemoval]:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramWebhookRemoval).order_by(TelegramWebhookRemoval.created_at)
        )
        return list(result.scalars().all())


async def _insert_legacy(
    session_factory,
    customer_id,
    agent_id,
    *,
    token: str = TOKEN_A,
    secret: str | None = "legacy_secret",
    is_active: bool = True,
    webhook_status: str = "legacy_unverified",
    bot_telegram_id: int | None = None,
    encrypted: bytes | None = None,
    created_at: datetime | None = None,
    bot_username: str | None = "bot_a",
) -> TelegramBotConfig:
    async with session_factory() as session:
        config = TelegramBotConfig(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            bot_token_encrypted=(
                encrypted if encrypted is not None else encrypt_value(token)
            ),
            bot_telegram_id=bot_telegram_id,
            bot_username=bot_username,
            webhook_secret_token=secret,
            webhook_status=webhook_status,
            is_active=is_active,
        )
        if created_at is not None:
            config.created_at = created_at
            config.updated_at = created_at
        session.add(config)
        await session.commit()
        await session.refresh(config)
        return config


def _webhook_post(
    client: TestClient,
    config_id,
    secret: str | None,
    *,
    update_id: int = 1,
    text_value: str = "Привет",
):
    headers = {}
    if secret is not None:
        headers["X-Telegram-Bot-Api-Secret-Token"] = secret
    payload = {
        "update_id": update_id,
        "message": {
            "message_id": 1,
            "from": {"id": 777, "is_bot": False, "first_name": "Client"},
            "chat": {"id": 555, "type": "private"},
            "date": 0,
            "text": text_value,
        },
    }
    return client.post(
        f"/api/v1/telegram/webhook/{config_id}", json=payload, headers=headers
    )


def _patch_webhook_handler(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    async def fake_handle(
        self,
        bot_config,
        chat_id,
        text,
        from_id,
        from_name,
        bot_token=None,
    ):
        calls.append(
            {
                "config_id": bot_config.id,
                "chat_id": chat_id,
                "text": text,
                "bot_token": bot_token,
            }
        )

    monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
    return calls


# ---------------------------------------------------------------------------
# Legacy / recovery
# ---------------------------------------------------------------------------


class TestLegacyAndRecovery:
    async def test_legacy_state_is_unverified_not_active_and_inactive_display(
        self, client, session_factory
    ):
        user, (agent_active, agent_inactive) = await _seed_tenant(
            session_factory, agents=2
        )
        cfg_active = await _insert_legacy(
            session_factory, user.customer_id, agent_active, is_active=True
        )
        await _insert_legacy(
            session_factory,
            user.customer_id,
            agent_inactive,
            is_active=False,
            token=TOKEN_B,
        )

        resp = client.get(_url(agent_active), headers=_headers(user))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "legacy_unverified"
        assert body["is_active"] is True
        assert body["webhook"]["status"] == "legacy_unverified"
        assert body["webhook"]["verified"] is False
        assert body["webhook"]["configured_at"] is None
        assert body["webhook"]["verified_at"] is None
        assert TOKEN_A not in resp.text
        assert cfg_active.webhook_secret_token not in resp.text

        inactive = client.get(_url(agent_inactive), headers=_headers(user)).json()
        assert inactive["status"] == "legacy_unverified"
        assert inactive["is_active"] is False

    async def test_legacy_bot_blocked_for_other_agent_and_same_agent_reconnect_keeps_webhook(
        self, client, session_factory
    ):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        cfg = await _insert_legacy(session_factory, user_a.customer_id, agent_a)
        url = expected_webhook_url(cfg.id)
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": url,
            "secret": "legacy_secret",
            "token": TOKEN_A,
        }
        old_secret = cfg.webhook_secret_token

        # Тот же бот (legacy без bot_telegram_id) не может быть уведён другому агенту.
        blocked = client.put(
            _url(agent_b), json={"bot_token": TOKEN_A}, headers=_headers(user_b)
        )
        assert blocked.status_code == 409
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        check_blocked = client.post(
            _url(agent_b, "connection/check"),
            json={"bot_token": TOKEN_A},
            headers=_headers(user_b),
        )
        assert check_blocked.status_code == 409
        row = await _db_config(session_factory, agent_a)
        assert row is not None and row.bot_telegram_id is None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == old_secret

        # Переподключение того же бота к тому же агенту — это НЕ замена другого
        # бота: webhook того же бота удалять нельзя.
        FakeTelegram.calls = []
        ok = client.put(
            _url(agent_a), json={"bot_token": TOKEN_A}, headers=_headers(user_a)
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "active"
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        row = await _db_config(session_factory, agent_a)
        assert row is not None
        assert row.bot_telegram_id == BOT_A.bot_id
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token != old_secret
        assert FakeTelegram.webhooks[BOT_A.bot_id]["url"] == url
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == row.webhook_secret_token

        # Перевыпущенный токен того же бота — тоже не удаляем webhook.
        FakeTelegram.calls = []
        reissued = client.put(
            _url(agent_a), json={"bot_token": TOKEN_A2}, headers=_headers(user_a)
        )
        assert reissued.status_code == 200, reissued.text
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        row = await _db_config(session_factory, agent_a)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A2
        assert row.bot_telegram_id == BOT_A.bot_id
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == row.webhook_secret_token

    async def test_recovery_resolves_one_of_duplicate_legacy_rows_safely(
        self, session_factory
    ):
        org1 = await _create_org(session_factory)
        org2 = await _create_org(session_factory)
        a1, a2 = uuid4(), uuid4()
        async with session_factory() as session:
            session.add(Agent(id=a1, customer_id=org1.id, name="A1"))
            session.add(Agent(id=a2, customer_id=org2.id, name="A2"))
            await session.commit()
        row1 = await _insert_legacy(
            session_factory,
            org1.id,
            a1,
            token=TOKEN_A,
            secret="secret1",
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        row2 = await _insert_legacy(
            session_factory,
            org2.id,
            a2,
            token=TOKEN_A,
            secret="secret2",
            created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )

        async with session_factory() as session:
            report = await recover_legacy_telegram_connections(session)
        assert report["resolved"] == 1
        assert report["conflicts"] == 1
        assert report["invalid"] == 0
        assert report["transient"] == 0

        async with session_factory() as session:
            cfg1 = await session.get(TelegramBotConfig, row1.id)
            cfg2 = await session.get(TelegramBotConfig, row2.id)
            assert cfg1 is not None and cfg2 is not None
            assert cfg1.bot_telegram_id == BOT_A.bot_id
            assert cfg1.webhook_status == "legacy_unverified"
            assert cfg1.is_active is True
            assert decrypt_value(cfg1.bot_token_encrypted) == TOKEN_A
            assert cfg1.webhook_secret_token == "secret1"
            assert cfg1.bot_first_name == BOT_A.first_name
            assert cfg1.verified_at is not None

            # Дубликат не удалён и не деактивирован автоматически.
            assert cfg2.bot_telegram_id is None
            assert cfg2.webhook_status == "legacy_unverified"
            assert cfg2.is_active is True
            assert decrypt_value(cfg2.bot_token_encrypted) == TOKEN_A
            assert cfg2.webhook_secret_token == "secret2"
            assert cfg2.last_operation_error and "Конфликт" in cfg2.last_operation_error
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)

        # Повторный запуск идемпотентен и не перезаписывает первую строку.
        async with session_factory() as session:
            again = await recover_legacy_telegram_connections(session)
        assert again["resolved"] == 0
        assert again["conflicts"] == 1
        async with session_factory() as session:
            cfg1 = await session.get(TelegramBotConfig, row1.id)
            assert cfg1 is not None and cfg1.bot_telegram_id == BOT_A.bot_id

    async def test_recovery_handles_invalid_unreadable_and_transient_credentials(
        self, session_factory
    ):
        org = await _create_org(session_factory)
        a_invalid, a_unreadable, a_transient = uuid4(), uuid4(), uuid4()
        async with session_factory() as session:
            for i, aid in enumerate((a_invalid, a_unreadable, a_transient)):
                session.add(Agent(id=aid, customer_id=org.id, name=f"Agent {i}"))
            await session.commit()
        unknown = "999999999:AAH_unknown_0123456789abcdefghijklmn"
        row_invalid = await _insert_legacy(
            session_factory, org.id, a_invalid, token=unknown
        )
        row_unreadable = await _insert_legacy(
            session_factory,
            org.id,
            a_unreadable,
            encrypted=b"broken-ciphertext",
            secret="keep-secret",
        )
        FakeTelegram.get_me_errors[TOKEN_C] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        row_transient = await _insert_legacy(
            session_factory, org.id, a_transient, token=TOKEN_C, secret="secret-c"
        )

        async with session_factory() as session:
            report = await recover_legacy_telegram_connections(session)
        assert report["invalid"] == 2
        assert report["transient"] == 1
        assert report["resolved"] == 0

        async with session_factory() as session:
            inv = await session.get(TelegramBotConfig, row_invalid.id)
            unr = await session.get(TelegramBotConfig, row_unreadable.id)
            tr = await session.get(TelegramBotConfig, row_transient.id)
            assert inv is not None and unr is not None and tr is not None
            assert inv.webhook_status == "error"
            assert inv.is_active is False
            assert inv.webhook_configured_at is None
            assert inv.webhook_verified_at is None
            assert decrypt_value(inv.bot_token_encrypted) == unknown
            assert inv.webhook_secret_token == "legacy_secret"

            assert unr.webhook_status == "error"
            assert unr.is_active is False
            assert bytes(unr.bot_token_encrypted) == b"broken-ciphertext"
            assert unr.webhook_secret_token == "keep-secret"

            # Временная ошибка ничего не меняет.
            assert tr.webhook_status == "legacy_unverified"
            assert tr.is_active is True
            assert tr.bot_telegram_id is None
            assert decrypt_value(tr.bot_token_encrypted) == TOKEN_C
            assert tr.webhook_secret_token == "secret-c"

        FakeTelegram.get_me_errors.pop(TOKEN_C)
        async with session_factory() as session:
            report2 = await recover_legacy_telegram_connections(session)
        assert report2["resolved"] == 1
        async with session_factory() as session:
            tr = await session.get(TelegramBotConfig, row_transient.id)
            assert tr is not None
            assert tr.bot_telegram_id == 333333333
            assert tr.webhook_status == "legacy_unverified"
            assert tr.is_active is True

    async def test_stored_configured_without_verification_is_not_shown_active(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        cfg = await _insert_legacy(
            session_factory,
            user.customer_id,
            agent_id,
            secret="s",
            is_active=True,
            webhook_status="configured",
        )
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.bot_telegram_id = BOT_A.bot_id
            row.webhook_configured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
            row.webhook_verified_at = None
            await session.commit()
        state = client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["status"] == "legacy_unverified"
        assert state["webhook"]["status"] == "configured"
        assert state["webhook"]["verified"] is False
        assert state["webhook"]["verified_at"] is None

        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": "s",
            "token": TOKEN_A,
        }
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        ).json()
        assert verified["status"] == "active"
        assert verified["webhook"]["verified"] is True

    async def test_verify_legacy_webhook_confirms_identity_and_recovers_active(
        self, client, session_factory
    ):
        user, (agent_id, agent_no_secret) = await _seed_tenant(
            session_factory, agents=2
        )
        cfg = await _insert_legacy(session_factory, user.customer_id, agent_id)
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": "legacy_secret",
            "token": TOKEN_A,
        }
        FakeTelegram.calls = []
        resp = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "active"
        assert body["bot"]["bot_id"] == BOT_A.bot_id
        assert body["webhook"]["status"] == "configured"
        assert body["webhook"]["verified"] is True
        assert body["webhook"]["verified_at"] is not None
        assert body["webhook"]["configured_at"] is not None
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.bot_telegram_id == BOT_A.bot_id
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert row.webhook_verified_at is not None

        # Legacy без секрета: при подтверждённом URL переустанавливаем webhook
        # с новым секретом, иначе входящие обновления нечем проверить.
        cfg2 = await _insert_legacy(
            session_factory,
            user.customer_id,
            agent_no_secret,
            token=TOKEN_B,
            secret=None,
        )
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": expected_webhook_url(cfg2.id),
            "secret": "",
            "token": TOKEN_B,
        }
        FakeTelegram.calls = []
        resp2 = client.post(
            _url(agent_no_secret, "connection/webhook/verify"),
            headers=_headers(user),
        )
        assert resp2.status_code == 200, resp2.text
        assert resp2.json()["status"] == "active"
        assert ("set_webhook", TOKEN_B) in FakeTelegram.calls
        row2 = await _db_config(session_factory, agent_no_secret)
        assert row2 is not None and row2.webhook_secret_token is not None
        assert (
            FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == row2.webhook_secret_token
        )


# ---------------------------------------------------------------------------
# Replacement safety / durable cleanup
# ---------------------------------------------------------------------------


class TestReplacementSafety:
    async def test_failed_replacement_different_bot_keeps_old_active(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        assert (
            client.put(
                _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
            ).status_code
            == 200
        )
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        old_secret = cfg.webhook_secret_token
        old_url = expected_webhook_url(cfg.id)

        FakeTelegram.webhook_error = TelegramApiError(
            "webhook_host_unreachable",
            "Telegram не смог найти адрес приложения.",
        )
        FakeTelegram.calls = []
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert resp.status_code == 422, resp.text
        assert TOKEN_B not in resp.text and TOKEN_A not in resp.text
        assert "прежний бот остался подключён" in resp.json()["detail"]
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        assert FakeTelegram.last_webhook == (expected_webhook_url(cfg.id), old_secret)

        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.bot_telegram_id == BOT_A.bot_id
        assert row.is_active is True
        assert row.webhook_status == "configured"
        assert row.webhook_secret_token == old_secret
        assert row.pending_operation is None
        assert row.pending_bot_telegram_id is None
        assert row.pending_bot_token_encrypted is None
        assert row.last_operation_error is not None
        assert "прежний бот остался подключён" in row.last_operation_error
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": old_url,
            "secret": old_secret,
            "token": TOKEN_A,
        }
        assert BOT_B.bot_id not in FakeTelegram.webhooks

        state = client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["status"] == "active"
        assert state["bot"]["bot_id"] == BOT_A.bot_id
        assert "прежний бот остался подключён" in state["last_error"]

    async def test_confirmed_replacement_rejection_returns_502_and_keeps_old(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.set_webhook_errors[TOKEN_B] = TelegramApiError(
            "rate_limited",
            "Telegram временно ограничил запросы. Подождите минуту и повторите.",
        )
        before = await _db_config(session_factory, agent_id)
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert resp.status_code == 502
        row = await _db_config(session_factory, agent_id)
        assert row is not None and before is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == before.webhook_secret_token
        assert row.is_active is True
        assert row.pending_operation is None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A

    async def test_failed_replacement_same_bot_reissued_token_keeps_old_and_retry_succeeds(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        before = await _db_config(session_factory, agent_id)
        assert before is not None

        FakeTelegram.webhook_error = TelegramApiError(
            "webhook_certificate_invalid", "SSL error"
        )
        FakeTelegram.calls = []
        failed = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A2}, headers=_headers(user)
        )
        assert failed.status_code == 422
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == before.webhook_secret_token
        assert (
            FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == before.webhook_secret_token
        )
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)

        FakeTelegram.webhook_error = None
        FakeTelegram.calls = []
        ok = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A2}, headers=_headers(user)
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "active"
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A2
        assert row.bot_telegram_id == BOT_A.bot_id
        assert row.webhook_secret_token != before.webhook_secret_token
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == row.webhook_secret_token

    async def test_replacement_old_cleanup_failure_is_queued_and_retried(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        FakeTelegram.calls = []
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "active"
        assert body["bot"]["bot_id"] == BOT_B.bot_id
        assert body["webhook"]["cleanup_pending"] is True

        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_B
        assert BOT_A.bot_id in FakeTelegram.webhooks  # старый webhook ещё жив
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == row.webhook_secret_token
        jobs = await _removal_jobs(session_factory)
        assert len(jobs) == 1
        job = jobs[0]
        assert job.reason == "replace"
        assert job.bot_telegram_id == BOT_A.bot_id
        assert job.source_config_id == cfg.id
        assert decrypt_value(job.bot_token_encrypted) == TOKEN_A
        assert TOKEN_A not in repr(job)

        state = client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["webhook"]["cleanup_pending"] is True

        # Фоновая задача/повтор cleanup снимает старый webhook; пользовательские
        # HTTP-операции больше не запускают глобальный cleanup синхронно.
        FakeTelegram.delete_errors.pop(TOKEN_A)
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed >= 1
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_B.bot_id in FakeTelegram.webhooks
        assert await _removal_jobs(session_factory) == []
        verify = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verify.status_code == 200, verify.text
        assert verify.json()["status"] == "active"
        state = client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["webhook"]["cleanup_pending"] is False
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls

    async def test_pending_cleanup_never_deletes_webhook_of_reconnected_bot(
        self, client, session_factory
    ):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        client.put(_url(agent_a), json={"bot_token": TOKEN_A}, headers=_headers(user_a))
        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        replaced = client.put(
            _url(agent_a), json={"bot_token": TOKEN_B}, headers=_headers(user_a)
        )
        assert replaced.status_code == 200
        assert len(await _removal_jobs(session_factory)) == 1

        # Пока задание на снятие старого webhook не выполнено, бота A
        # переподключают к другому агенту (задание всё ещё не может удалиться).
        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        reconnected = client.put(
            _url(agent_b), json={"bot_token": TOKEN_A}, headers=_headers(user_b)
        )
        assert reconnected.status_code == 200, reconnected.text
        cfg_b = await _db_config(session_factory, agent_b)
        assert cfg_b is not None
        new_webhook = FakeTelegram.webhooks[BOT_A.bot_id].copy()
        assert new_webhook["url"] == expected_webhook_url(cfg_b.id)
        assert new_webhook["secret"] == cfg_b.webhook_secret_token

        FakeTelegram.delete_errors.pop(TOKEN_A)
        FakeTelegram.calls = []
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        # Задание признано устаревшим: deleteWebhook для активного бота не вызван.
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == new_webhook
        assert await _removal_jobs(session_factory) == []


# ---------------------------------------------------------------------------
# Webhook verification / configure errors
# ---------------------------------------------------------------------------


class TestVerifyAndConfigureState:
    async def test_verify_detects_external_deletion_url_change_and_recovers(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        cfg_id = cfg.id

        # Внешнее удаление webhook в Telegram: GET не опрашивает Telegram, но
        # явная проверка обязана обнаружить и сохранить это состояние.
        FakeTelegram.webhooks.pop(BOT_A.bot_id)
        stored = client.get(_url(agent_id), headers=_headers(user)).json()
        assert stored["status"] == "active"
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "webhook_error"
        assert body["is_active"] is False
        assert body["webhook"]["status"] == "not_configured"
        assert body["webhook"]["configured_at"] is None
        assert body["webhook"]["verified_at"] is None
        assert body["webhook"]["last_error"]
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "not_configured"
        assert row.webhook_configured_at is None
        assert row.webhook_verified_at is None
        assert row.is_active is False

        # Восстановление: webhook снова настроен в Telegram (например, вручную),
        # проверка возвращает stale error к active.
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg_id),
            "secret": row.webhook_secret_token or "",
            "token": TOKEN_A,
        }
        recovered = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        ).json()
        assert recovered["status"] == "active"
        assert recovered["webhook"]["verified"] is True
        assert recovered["webhook"]["configured_at"] is not None
        assert recovered["webhook"]["verified_at"] is not None

        # Подмена URL в Telegram.
        FakeTelegram.webhooks[BOT_A.bot_id]["url"] = "https://other.example/hook"
        changed = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        ).json()
        assert changed["status"] == "webhook_error"
        assert changed["webhook"]["status"] == "error"
        assert changed["is_active"] is False
        assert "другой адрес" in changed["webhook"]["last_error"]

    async def test_verify_transient_error_returns_502_without_corrupting_state(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        before = await _db_config(session_factory, agent_id)
        assert before is not None
        FakeTelegram.get_webhook_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        resp = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert resp.status_code == 502
        assert (
            resp.json()["detail"] == "Telegram не ответил вовремя. Повторите попытку."
        )
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        assert row.webhook_verified_at == before.webhook_verified_at
        assert row.webhook_last_error is None

    async def test_verify_revoked_token_persists_error_state(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.get_webhook_errors[TOKEN_A] = TelegramApiError(
            "invalid_token", "Telegram не принял токен."
        )
        resp = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "webhook_error"
        assert body["is_active"] is False
        assert body["webhook"]["configured_at"] is None
        assert body["webhook"]["verified_at"] is None
        assert "не принял токен" in body["webhook"]["last_error"]
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "error"
        assert row.webhook_verified_at is None
        assert row.is_active is False

    async def test_configure_failure_clears_stale_configured_at_and_retry_restores(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.set_webhook_errors[TOKEN_A] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        resp = client.post(_url(agent_id, "connection/webhook"), headers=_headers(user))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "webhook_error"
        assert body["is_active"] is False
        assert body["webhook"]["status"] == "error"
        assert body["webhook"]["configured_at"] is None
        assert body["webhook"]["verified_at"] is None
        assert body["webhook"]["last_error"]
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_configured_at is None
        assert row.webhook_verified_at is None
        assert row.webhook_last_error
        assert row.is_active is False

        FakeTelegram.set_webhook_errors.pop(TOKEN_A)
        retry = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        ).json()
        assert retry["status"] == "active"
        assert retry["webhook"]["configured_at"] is not None
        assert retry["webhook"]["verified_at"] is not None

    async def test_unreadable_token_updates_persisted_state_on_configure_and_verify(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        async with session_factory() as session:
            row = (
                await session.execute(
                    select(TelegramBotConfig).where(
                        TelegramBotConfig.agent_id == agent_id
                    )
                )
            ).scalar_one()
            row.bot_token_encrypted = b"corrupted"
            await session.commit()

        configured = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        )
        assert configured.status_code == 409
        assert "не удаётся прочитать" in configured.json()["detail"]
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "error"
        assert row.webhook_configured_at is None
        assert row.webhook_verified_at is None
        assert row.is_active is False
        assert (
            row.webhook_last_error and "не удаётся прочитать" in row.webhook_last_error
        )

        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200
        assert verified.json()["status"] == "webhook_error"
        assert verified.json()["webhook"]["configured_at"] is None


# ---------------------------------------------------------------------------
# Disconnect / lifecycle deletion guarantees
# ---------------------------------------------------------------------------


class TestDisconnectAndLifecycle:
    async def test_disconnect_transient_failure_keeps_credentials_for_retry(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        before = await _db_config(session_factory, agent_id)
        assert before is not None
        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        failed = client.delete(_url(agent_id), headers=_headers(user))
        assert failed.status_code == 502, failed.text
        assert "Telegram не ответил вовремя" in failed.json()["detail"]
        assert TOKEN_A not in failed.text
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.is_active is True
        assert row.webhook_status == "configured"
        assert (
            row.last_operation_error
            and "Не удалось снять webhook" in row.last_operation_error
        )
        assert BOT_A.bot_id in FakeTelegram.webhooks
        # GET показывает, что бот всё ещё подключён и ошибку операции.
        state = client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["status"] == "active"
        assert state["last_error"]

        FakeTelegram.delete_errors.pop(TOKEN_A)
        ok = client.delete(_url(agent_id), headers=_headers(user))
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "not_connected"
        assert await _db_config(session_factory, agent_id) is None
        assert BOT_A.bot_id not in FakeTelegram.webhooks

    async def test_disconnect_revoked_token_is_confirmed_and_unreadable_not_claimed(
        self, client, session_factory
    ):
        user, (agent_id, agent_bad) = await _seed_tenant(session_factory, agents=2)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.invalid_tokens.add(TOKEN_A)
        revoked = client.delete(_url(agent_id), headers=_headers(user))
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["status"] == "not_connected"
        assert await _db_config(session_factory, agent_id) is None
        FakeTelegram.webhooks.pop(BOT_A.bot_id, None)

        client.put(_url(agent_bad), json={"bot_token": TOKEN_B}, headers=_headers(user))
        async with session_factory() as session:
            row = (
                await session.execute(
                    select(TelegramBotConfig).where(
                        TelegramBotConfig.agent_id == agent_bad
                    )
                )
            ).scalar_one()
            row.bot_token_encrypted = b"corrupted"
            await session.commit()
        unreadable = client.delete(_url(agent_bad), headers=_headers(user))
        assert unreadable.status_code == 409
        assert "не подтверждено" in unreadable.json()["detail"]
        row = await _db_config(session_factory, agent_bad)
        assert row is not None
        assert row.webhook_status == "error"
        assert row.is_active is False
        assert row.last_operation_error

    async def test_disconnect_removes_active_and_pending_webhooks(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        pending_secret = "pending_secret_for_test"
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
        FakeTelegram.calls = []
        resp = client.delete(_url(agent_id), headers=_headers(user))
        assert resp.status_code == 200, resp.text
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        assert ("delete_webhook", TOKEN_B) in FakeTelegram.calls
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_B.bot_id not in FakeTelegram.webhooks
        assert await _db_config(session_factory, agent_id) is None

    async def test_agent_delete_requires_confirmed_webhook_removal(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.delete_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        failed = client.delete(f"/api/v1/agents/{agent_id}", headers=_headers(user))
        assert failed.status_code == 502, failed.text
        async with session_factory() as session:
            assert await session.get(Agent, agent_id) is not None
        row = await _db_config(session_factory, agent_id)
        assert row is not None and decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert BOT_A.bot_id in FakeTelegram.webhooks

        FakeTelegram.delete_errors.pop(TOKEN_A)
        ok = client.delete(f"/api/v1/agents/{agent_id}", headers=_headers(user))
        assert ok.status_code == 204, ok.text
        async with session_factory() as session:
            assert await session.get(Agent, agent_id) is None
        assert await _db_config(session_factory, agent_id) is None
        assert BOT_A.bot_id not in FakeTelegram.webhooks

    async def test_agent_delete_with_revoked_token_succeeds(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        FakeTelegram.invalid_tokens.add(TOKEN_A)
        resp = client.delete(f"/api/v1/agents/{agent_id}", headers=_headers(user))
        assert resp.status_code == 204, resp.text
        assert await _db_config(session_factory, agent_id) is None
        FakeTelegram.webhooks.pop(BOT_A.bot_id, None)

    async def test_organization_delete_removes_all_bots_and_aborts_on_transient_error(
        self, client, session_factory
    ):
        platform = await _create_org(session_factory, "Platform")
        async with session_factory() as session:
            admin = User(
                id=uuid4(),
                customer_id=platform.id,
                email=f"admin-{uuid4()}@test.com",
                password_hash="hash",
                role="admin",
            )
            session.add(admin)
            await session.commit()
        target = await _create_org(session_factory, "Target org")
        agents = [uuid4(), uuid4()]
        async with session_factory() as session:
            for i, aid in enumerate(agents):
                session.add(Agent(id=aid, customer_id=target.id, name=f"Target {i}"))
            await session.commit()
        headers = _headers(admin, tenant_id=target.id)
        for agent_id, token in zip(agents, (TOKEN_A, TOKEN_B)):
            resp = client.put(
                _url(agent_id), json={"bot_token": token}, headers=headers
            )
            assert resp.status_code == 200, resp.text
        assert set(FakeTelegram.webhooks) == {BOT_A.bot_id, BOT_B.bot_id}

        # Временная ошибка на втором боте: удаление организации не выполнено,
        # credentials обоих ботов сохранены; первый webhook уже снят и его
        # состояние зафиксировано, второй можно повторить.
        FakeTelegram.delete_errors[TOKEN_B] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя."
        )
        failed = client.delete(f"/api/v1/customers/{target.id}", headers=headers)
        assert failed.status_code == 502, failed.text
        async with session_factory() as session:
            assert await session.get(CustomerAccount, target.id) is not None
        cfg_a = await _db_config(session_factory, agents[0])
        cfg_b = await _db_config(session_factory, agents[1])
        assert cfg_a is not None and cfg_b is not None
        assert cfg_a.webhook_status == "not_configured"
        assert cfg_a.is_active is False
        assert cfg_b.webhook_status == "configured"
        assert cfg_b.is_active is True
        assert cfg_b.last_operation_error
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert BOT_B.bot_id in FakeTelegram.webhooks

        FakeTelegram.delete_errors.pop(TOKEN_B)
        ok = client.delete(f"/api/v1/customers/{target.id}", headers=headers)
        assert ok.status_code == 204, ok.text
        async with session_factory() as session:
            assert await session.get(CustomerAccount, target.id) is None
        assert FakeTelegram.webhooks == {}

    async def test_legacy_setup_webhook_endpoint_is_removed(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        before = (cfg.webhook_status, cfg.webhook_secret_token)
        FakeTelegram.calls = []
        resp = client.post(
            f"/api/v1/telegram/setup-webhook/{cfg.id}",
            headers=_headers(user),
        )
        assert resp.status_code in (404, 405)
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert (row.webhook_status, row.webhook_secret_token) == before


class TestAccessAndCapabilities:
    async def test_manager_without_capability_denied_on_every_endpoint(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory, role="manager")
        headers = _headers(user)
        assert client.get(_url(agent_id), headers=headers).status_code == 403
        assert (
            client.post(
                _url(agent_id, "connection/check"),
                json={"bot_token": TOKEN_A},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.put(
                _url(agent_id),
                json={"bot_token": TOKEN_A},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                _url(agent_id, "connection/webhook"), headers=headers
            ).status_code
            == 403
        )
        assert (
            client.post(
                _url(agent_id, "connection/webhook/verify"), headers=headers
            ).status_code
            == 403
        )
        assert client.delete(_url(agent_id), headers=headers).status_code == 403
        assert FakeTelegram.calls == []
        assert await _db_config(session_factory, agent_id) is None

    async def test_other_tenant_agent_is_404_for_all_endpoints_including_verify(
        self, client, session_factory
    ):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        client.put(_url(agent_a), json={"bot_token": TOKEN_A}, headers=_headers(user_a))
        before = await _db_config(session_factory, agent_a)
        assert before is not None
        calls_before = list(FakeTelegram.calls)
        h = _headers(user_b)
        assert client.get(_url(agent_a), headers=h).status_code == 404
        assert (
            client.put(
                _url(agent_a), json={"bot_token": TOKEN_B}, headers=h
            ).status_code
            == 404
        )
        assert (
            client.post(
                _url(agent_a, "connection/check"),
                json={"bot_token": TOKEN_B},
                headers=h,
            ).status_code
            == 404
        )
        assert (
            client.post(_url(agent_a, "connection/webhook"), headers=h).status_code
            == 404
        )
        assert (
            client.post(
                _url(agent_a, "connection/webhook/verify"), headers=h
            ).status_code
            == 404
        )
        assert client.delete(_url(agent_a), headers=h).status_code == 404
        after = await _db_config(session_factory, agent_a)
        assert after is not None
        assert decrypt_value(after.bot_token_encrypted) == TOKEN_A
        assert after.webhook_secret_token == before.webhook_secret_token
        assert FakeTelegram.calls == calls_before
        # Чужой агент b остался без подключения.
        assert await _db_config(session_factory, agent_b) is None

    async def test_unauthenticated_all_endpoints_401(self, client, session_factory):
        _, (agent_id,) = await _seed_tenant(session_factory)
        assert client.get(_url(agent_id)).status_code == 401
        assert (
            client.put(_url(agent_id), json={"bot_token": TOKEN_A}).status_code == 401
        )
        assert (
            client.post(
                _url(agent_id, "connection/check"), json={"bot_token": TOKEN_A}
            ).status_code
            == 401
        )
        assert client.post(_url(agent_id, "connection/webhook")).status_code == 401
        assert (
            client.post(_url(agent_id, "connection/webhook/verify")).status_code == 401
        )
        assert client.delete(_url(agent_id)).status_code == 401


# ---------------------------------------------------------------------------
# Secrets / validation / logs
# ---------------------------------------------------------------------------


class TestSecretsAndValidation:
    @pytest.mark.parametrize(
        "payload",
        [
            {"bot_token": {"secret": TOKEN_A}},
            {"bot_token": 123456789},
            {"bot_token": [TOKEN_A]},
            {"bot_token": True},
        ],
    )
    async def test_wrong_token_json_type_never_echoes_secret(
        self, client, session_factory, capsys, payload
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        for method, url in (
            ("put", _url(agent_id)),
            ("post", _url(agent_id, "connection/check")),
        ):
            resp = getattr(client, method)(url, json=payload, headers=_headers(user))
            assert resp.status_code == 422
            assert TOKEN_A not in resp.text
            assert TOKEN_A.split(":")[1] not in resp.text
            assert "AAH_tokenA" not in resp.text
            assert '"input"' not in resp.text
        assert FakeTelegram.calls == []
        assert await _db_config(session_factory, agent_id) is None
        captured = capsys.readouterr()
        assert TOKEN_A not in captured.out + captured.err

    async def test_invalid_json_body_with_token_is_not_echoed(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        body = '{"bot_token": "' + TOKEN_A + '"'
        resp = client.put(
            _url(agent_id),
            content=body,
            headers={**_headers(user), "Content-Type": "application/json"},
        )
        assert resp.status_code == 422
        assert TOKEN_A not in resp.text

    async def test_encryption_failure_is_safe_and_does_not_log_token(
        self, client, session_factory, monkeypatch, capsys
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)

        def broken_encrypt(value: str) -> bytes:
            raise RuntimeError(f"master key error for {value}")

        monkeypatch.setattr(
            "app.services.telegram_connection.encrypt_value", broken_encrypt
        )
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert resp.status_code == 500
        assert TOKEN_A not in resp.text
        assert "AAH_tokenA" not in resp.text
        assert "зашифровать токен" in resp.json()["detail"]
        assert await _db_config(session_factory, agent_id) is None
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        captured = capsys.readouterr()
        assert TOKEN_A not in captured.out + captured.err
        assert "AAH_tokenA" not in captured.out + captured.err

    async def test_db_save_failure_message_with_token_is_sanitized(
        self, session_factory, monkeypatch, capsys
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)

            async def failing_commit():
                raise RuntimeError(f"insert failed for {TOKEN_A}")

            monkeypatch.setattr(session, "commit", failing_commit)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.connect(agent_id, TOKEN_A)
        assert exc.value.code == "storage_error"
        assert TOKEN_A not in str(exc.value) and TOKEN_A not in exc.value.message
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        captured = capsys.readouterr()
        assert TOKEN_A not in captured.out + captured.err
        assert await _db_config(session_factory, agent_id) is None

    async def test_successful_flow_logs_and_responses_never_contain_secrets(
        self, client, session_factory, capsys
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert resp.status_code == 200
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        secret = cfg.webhook_secret_token
        assert secret is not None
        assert not any(
            TOKEN_A in r.text or secret in r.text
            for r in (
                resp,
                client.get(_url(agent_id), headers=_headers(user)),
                client.post(
                    _url(agent_id, "connection/webhook/verify"),
                    headers=_headers(user),
                ),
            )
        )
        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert TOKEN_A not in output
        assert TOKEN_A.split(":")[1] not in output
        assert secret not in output


# ---------------------------------------------------------------------------
# Full end-to-end scenario
# ---------------------------------------------------------------------------


class TestFullConnectionScenario:
    async def test_connect_replace_verify_disconnect_end_to_end(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)

        # 1. connect A
        first = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert first.status_code == 200 and first.json()["status"] == "active"
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        cfg_id = cfg.id
        secret_a = cfg.webhook_secret_token
        assert secret_a
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(cfg_id),
            "secret": secret_a,
            "token": TOKEN_A,
        }

        # 2. webhook update accepted, duplicate deduped, missing/wrong denied
        assert _webhook_post(client, cfg_id, None, update_id=1).status_code == 403
        assert _webhook_post(client, cfg_id, "wrong", update_id=1).status_code == 403
        assert _webhook_post(client, cfg_id, secret_a, update_id=1).status_code == 200
        assert _webhook_post(client, cfg_id, secret_a, update_id=1).status_code == 200
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A

        # 3. replace with B: old webhook removed, new webhook set, same secret
        # scope collision must not block update_id=1 for the new real bot.
        second = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert second.status_code == 200 and second.json()["status"] == "active"
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None and cfg.id == cfg_id
        secret_b = cfg.webhook_secret_token
        assert secret_b and secret_b != secret_a
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert FakeTelegram.webhooks[BOT_B.bot_id] == {
            "url": expected_webhook_url(cfg_id),
            "secret": secret_b,
            "token": TOKEN_B,
        }
        assert _webhook_post(client, cfg_id, secret_a, update_id=1).status_code == 403
        assert _webhook_post(client, cfg_id, secret_b, update_id=1).status_code == 200
        assert _webhook_post(client, cfg_id, secret_b, update_id=1).status_code == 200
        assert len(handled) == 2 and handled[1]["bot_token"] == TOKEN_B
        async with session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(TelegramProcessedUpdate).where(
                            TelegramProcessedUpdate.bot_id == cfg_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert {(r.telegram_bot_id, r.update_id) for r in rows} == {
                (BOT_A.bot_id, 1),
                (BOT_B.bot_id, 1),
            }

        # 4. explicit verify confirms active
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200
        assert verified.json()["status"] == "active"
        assert verified.json()["webhook"]["verified"] is True

        # 5. disconnect removes webhook and token; repeated disconnect idempotent
        deleted = client.delete(_url(agent_id), headers=_headers(user))
        assert deleted.status_code == 200
        assert deleted.json()["status"] == "not_connected"
        assert await _db_config(session_factory, agent_id) is None
        assert FakeTelegram.webhooks == {}
        assert (
            client.get(_url(agent_id), headers=_headers(user)).json()["status"]
            == "not_connected"
        )
        assert client.delete(_url(agent_id), headers=_headers(user)).status_code == 200


# ---------------------------------------------------------------------------
# Pending replacement / no update loss
# ---------------------------------------------------------------------------


class TestPendingReplacementWebhookRouting:
    async def test_pending_and_active_secrets_route_updates_and_reconcile(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        cfg_id = cfg.id
        active_secret = cfg.webhook_secret_token
        assert active_secret

        pending_secret = "pending-secret-b"
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg_id)
            assert row is not None
            row.pending_bot_token_encrypted = encrypt_value(TOKEN_B)
            row.pending_bot_telegram_id = BOT_B.bot_id
            row.pending_bot_username = BOT_B.username
            row.pending_bot_first_name = BOT_B.first_name
            row.pending_webhook_secret_token = pending_secret
            row.pending_operation = "replace"
            row.pending_started_at = datetime.now(timezone.utc)
            await session.commit()

        # Старый секрет продолжает обслуживать старого бота (его webhook ещё
        # не снят), pending-секрет — нового (setWebhook уже мог пройти).
        assert (
            _webhook_post(client, cfg_id, active_secret, update_id=7).status_code == 200
        )
        assert (
            _webhook_post(client, cfg_id, pending_secret, update_id=7).status_code
            == 200
        )
        assert [h["bot_token"] for h in handled] == [TOKEN_A, TOKEN_B]
        assert (
            client.get(_url(agent_id), headers=_headers(user)).json()["status"]
            == "pending"
        )

        # getWebhookInfo для pending-бота показывает наш URL -> verify
        # завершает замену, снимает старый webhook и активирует нового бота.
        FakeTelegram.webhooks[BOT_B.bot_id] = {
            "url": expected_webhook_url(cfg_id),
            "secret": pending_secret,
            "token": TOKEN_B,
        }
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "active"
        assert body["bot"]["bot_id"] == BOT_B.bot_id
        assert body["webhook"]["status"] == "configured"
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation is None
        assert row.pending_webhook_secret_token is None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_B
        assert row.bot_telegram_id == BOT_B.bot_id
        assert BOT_A.bot_id not in FakeTelegram.webhooks

        # Старый секрет после завершения замены отклоняется, новый работает;
        # update_id=7 для нового реального бота уже обработан -> dedup.
        assert (
            _webhook_post(client, cfg_id, active_secret, update_id=8).status_code == 403
        )
        assert (
            _webhook_post(client, cfg_id, pending_secret, update_id=7).status_code
            == 200
        )
        assert len(handled) == 2
        assert (
            _webhook_post(client, cfg_id, pending_secret, update_id=8).status_code
            == 200
        )
        assert len(handled) == 3

    async def test_pending_rejected_by_telegram_is_cleared_keeping_old_active(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        active_secret = cfg.webhook_secret_token
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.pending_bot_token_encrypted = encrypt_value(TOKEN_B)
            row.pending_bot_telegram_id = BOT_B.bot_id
            row.pending_webhook_secret_token = "pending-b"
            row.pending_operation = "replace"
            row.pending_started_at = datetime.now(timezone.utc)
            await session.commit()

        # Telegram подтверждённо отклонил повторное применение pending-webhook.
        FakeTelegram.set_webhook_errors[TOKEN_B] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "active"
        assert body["bot"]["bot_id"] == BOT_A.bot_id
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation is None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == active_secret
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == active_secret
        assert (
            _webhook_post(client, cfg.id, active_secret, update_id=5).status_code == 200
        )
        assert (
            _webhook_post(client, cfg.id, "pending-b", update_id=6).status_code == 403
        )


class TestLostSetWebhookResponse:
    async def test_pending_reconnect_reapplies_secret_instead_of_trusting_url(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        active_secret = cfg.webhook_secret_token
        assert active_secret
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": expected_webhook_url(cfg.id),
            "secret": active_secret,
            "token": TOKEN_A,
        }

        # Backend перезапустился после commit pending-переподключения того же
        # бота, но ДО setWebhook: Telegram всё ещё использует старый secret S1.
        pending_secret = "pending-reconnect-secret"
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.pending_bot_token_encrypted = encrypt_value(TOKEN_A2)
            row.pending_bot_telegram_id = BOT_A.bot_id
            row.pending_bot_username = BOT_A.username
            row.pending_bot_first_name = BOT_A.first_name
            row.pending_webhook_secret_token = pending_secret
            row.pending_operation = "reconnect"
            row.pending_started_at = datetime.now(timezone.utc)
            await session.commit()

        FakeTelegram.calls = []
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "active"
        # Восстановление обязано повторно применить setWebhook с pending-секретом,
        # а не доверять совпадению URL.
        assert ("set_webhook", TOKEN_A2) in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(cfg.id),
            "secret": pending_secret,
            "token": TOKEN_A2,
        }
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation is None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A2
        assert row.webhook_secret_token == pending_secret
        assert row.webhook_status == "configured"
        assert row.is_active is True

        # Входящее обновление с фактическим секретом Telegram (новым) проходит.
        actual_secret = FakeTelegram.webhooks[BOT_A.bot_id]["secret"]
        assert (
            _webhook_post(client, cfg.id, actual_secret, update_id=100).status_code
            == 200
        )
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A2

    async def test_lost_response_on_connect_keeps_pending_and_processes_updates(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "pending"
        assert body["is_active"] is False
        assert body["webhook"]["status"] == "pending"
        assert body["webhook"]["last_error"]

        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        assert cfg.webhook_status == "pending"
        assert cfg.is_active is False
        actual_secret = FakeTelegram.webhooks[BOT_A.bot_id]["secret"]
        assert actual_secret == cfg.webhook_secret_token

        # Telegram уже применил webhook и шлёт обновления — backend не должен
        # отвечать 200 ignored; сообщение обрабатывается.
        accepted = _webhook_post(
            client, cfg.id, actual_secret, update_id=1, text_value="Привет"
        )
        assert accepted.status_code == 200
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A

        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A)
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "active"
        assert verified.json()["webhook"]["verified"] is True

    async def test_lost_response_on_retry_keeps_pending_and_processes_updates(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        secret = cfg.webhook_secret_token
        assert secret

        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        retried = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        )
        assert retried.status_code == 200, retried.text
        body = retried.json()
        assert body["status"] == "pending"
        assert body["is_active"] is False
        assert body["webhook"]["status"] == "pending"
        assert body["webhook"]["last_error"]

        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.webhook_status == "pending"
        assert row.is_active is False
        assert row.webhook_secret_token == secret
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == secret

        accepted = _webhook_post(client, cfg.id, secret, update_id=2)
        assert accepted.status_code == 200
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A

        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A)
        retried_ok = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        )
        assert retried_ok.status_code == 200, retried_ok.text
        assert retried_ok.json()["status"] == "active"
        recovered = await _db_config(session_factory, agent_id)
        assert recovered is not None
        assert recovered.webhook_status == "configured"
        assert recovered.is_active is True

    async def test_lost_response_on_reconnect_same_bot_keeps_both_secrets_routed(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        secret_s1 = cfg.webhook_secret_token
        assert secret_s1

        FakeTelegram.set_webhook_apply_then_errors[TOKEN_A2] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A2}, headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "pending"

        row = await _db_config(session_factory, agent_id)
        assert row is not None
        # Старое подключение не потеряно, pending intent сохранён.
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.webhook_secret_token == secret_s1
        assert row.pending_operation == "reconnect"
        assert row.pending_bot_token_encrypted is not None
        assert decrypt_value(row.pending_bot_token_encrypted) == TOKEN_A2
        secret_s2 = row.pending_webhook_secret_token
        assert secret_s2 and secret_s2 != secret_s1
        # Telegram применил setWebhook новым токеном/секретом до таймаута.
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == secret_s2
        assert FakeTelegram.webhooks[BOT_A.bot_id]["token"] == TOKEN_A2

        # Новый секрет (фактический в Telegram) и старый секрет (на случай,
        # если Telegram ещё не применил setWebhook) оба не теряют обновления.
        assert _webhook_post(client, cfg.id, secret_s2, update_id=1).status_code == 200
        assert _webhook_post(client, cfg.id, secret_s1, update_id=2).status_code == 200
        assert [h["bot_token"] for h in handled] == [TOKEN_A2, TOKEN_A]

        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_A2)
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "active"
        promoted = await _db_config(session_factory, agent_id)
        assert promoted is not None
        assert promoted.pending_operation is None
        assert decrypt_value(promoted.bot_token_encrypted) == TOKEN_A2
        assert promoted.webhook_secret_token == secret_s2
        assert FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == secret_s2
        assert _webhook_post(client, cfg.id, secret_s1, update_id=3).status_code == 403
        assert _webhook_post(client, cfg.id, secret_s2, update_id=3).status_code == 200
        assert len(handled) == 3

    async def test_lost_response_on_replace_different_bot_keeps_pending_and_recovers(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        secret_a = cfg.webhook_secret_token
        assert secret_a

        FakeTelegram.set_webhook_apply_then_errors[TOKEN_B] = TelegramApiError(
            "network_timeout", "Telegram не ответил вовремя. Повторите попытку."
        )
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "pending"
        row = await _db_config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation == "replace"
        secret_b = row.pending_webhook_secret_token
        assert secret_b
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == secret_b

        assert _webhook_post(client, cfg.id, secret_b, update_id=1).status_code == 200
        assert _webhook_post(client, cfg.id, secret_a, update_id=2).status_code == 200
        assert [h["bot_token"] for h in handled] == [TOKEN_B, TOKEN_A]

        FakeTelegram.set_webhook_apply_then_errors.pop(TOKEN_B)
        verified = client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "active"
        assert verified.json()["bot"]["bot_id"] == BOT_B.bot_id
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert _webhook_post(client, cfg.id, secret_a, update_id=3).status_code == 403

    async def test_inactive_intermediate_state_returns_503_not_200_ignored(
        self, client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        handled = _patch_webhook_handler(monkeypatch)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg = await _db_config(session_factory, agent_id)
        assert cfg is not None
        secret = cfg.webhook_secret_token
        assert secret

        # Подтверждённый отказ retry переводит в error/inactive, но старый
        # webhook в Telegram ещё может доставлять обновления.
        FakeTelegram.set_webhook_errors[TOKEN_A] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        failed = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        ).json()
        assert failed["status"] == "webhook_error"
        assert failed["is_active"] is False

        blocked = _webhook_post(client, cfg.id, secret, update_id=1)
        assert blocked.status_code == 503
        assert handled == []

        # После восстановления webhook то же обновление принимается и
        # обрабатывается (не было подтверждено 200 и потеряно).
        FakeTelegram.set_webhook_errors.pop(TOKEN_A)
        ok = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        ).json()
        assert ok["status"] == "active"
        accepted = _webhook_post(client, cfg.id, secret, update_id=1)
        assert accepted.status_code == 200
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A


class TestDurableRemovalDiagnostics:
    async def test_unreadable_removal_job_preserved_until_key_restored(
        self, session_factory, monkeypatch
    ):
        import app.services.telegram_connection as telegram_connection

        user, _ = await _seed_tenant(session_factory)
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": "https://app.example.com/api/v1/telegram/webhook/old",
            "secret": "old-secret",
            "token": TOKEN_A,
        }
        async with session_factory() as session:
            job = TelegramWebhookRemoval(
                customer_id=user.customer_id,
                source_config_id=uuid4(),
                bot_telegram_id=BOT_A.bot_id,
                bot_token_encrypted=encrypt_value(TOKEN_A),
                reason="replace",
                attempts=1,
            )
            session.add(job)
            await session.commit()
            job_id = job.id

        original_decrypt = telegram_connection.decrypt_value

        def missing_key(_data: bytes) -> str:
            raise ValueError("encryption key version unavailable")

        # Ключ расшифровки временно недоступен.
        monkeypatch.setattr(telegram_connection, "decrypt_value", missing_key)
        FakeTelegram.calls = []
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert BOT_A.bot_id in FakeTelegram.webhooks

        async with session_factory() as session:
            kept = await session.get(TelegramWebhookRemoval, job_id)
            assert kept is not None
            assert kept.attempts == 2
            assert kept.last_error
            assert "расшифровать" in kept.last_error or "ключ" in kept.last_error
            assert TOKEN_A not in (kept.last_error or "")
        assert len(await _removal_jobs(session_factory)) == 1

        # Ключ восстановлен — задание выполняется и webhook снимается.
        monkeypatch.setattr(telegram_connection, "decrypt_value", original_decrypt)
        async with session_factory() as session:
            processed2 = await retry_pending_webhook_removals(session)
        assert processed2 == 1
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        assert await _removal_jobs(session_factory) == []
