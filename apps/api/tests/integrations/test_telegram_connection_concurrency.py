"""Конкурентность, блокировки и сбои транзакций Telegram-подключения.

Проверяем реальную БД (advisory locks PostgreSQL) и stateful FakeTelegram:
- одновременный connect одного бота к разным агентам — побеждает один;
- connect/connect на один агент — итоговое состояние согласовано;
- reconnect во время disconnect не теряет новый webhook;
- сбой commit после setWebhook не теряет обновления (pending intent);
- сбой commit после deleteWebhook оставляет возможность повтора.
"""

from __future__ import annotations

import asyncio
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.crypto import decrypt_value, encrypt_value
from app.core.security import create_access_token
from app.integrations.telegram.client import TelegramApiError
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import TelegramBotConfig, TelegramWebhookRemoval
from app.services.telegram import TelegramService
from app.services.telegram_connection import (
    TelegramConnectionError,
    TelegramConnectionService,
)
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


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    return install_fake_telegram(monkeypatch)


async def _seed_tenant(session_factory, agents: int = 1):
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


def _headers(user: User) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


def _url(agent_id, suffix: str = "connection") -> str:
    return f"/api/v1/telegram/agents/{agent_id}/{suffix}"


async def _config(session_factory, agent_id) -> TelegramBotConfig | None:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        return cast(TelegramBotConfig | None, result.scalar_one_or_none())


async def _jobs(session_factory):
    async with session_factory() as session:
        result = await session.execute(select(TelegramWebhookRemoval))
        return list(result.scalars().all())


def _webhook_post(client: TestClient, config_id, secret: str, update_id: int = 1):
    payload = {
        "update_id": update_id,
        "message": {
            "message_id": 1,
            "from": {"id": 777, "is_bot": False, "first_name": "Client"},
            "chat": {"id": 555, "type": "private"},
            "date": 0,
            "text": "Привет",
        },
    }
    return client.post(
        f"/api/v1/telegram/webhook/{config_id}",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": secret},
    )


class TestConcurrencySerialization:
    async def test_concurrent_connect_same_bot_two_agents_only_one_wins(
        self, session_factory
    ):
        user, (agent_a, agent_b) = await _seed_tenant(session_factory, agents=2)
        gate = asyncio.Event()
        FakeTelegram.set_webhook_gates[TOKEN_A] = gate

        async def run(agent_id):
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                try:
                    return await service.connect(agent_id, TOKEN_A)
                except TelegramConnectionError as exc:
                    return exc

        first = asyncio.create_task(run(agent_a))
        await asyncio.sleep(0.05)
        second = asyncio.create_task(run(agent_b))
        await asyncio.sleep(0.05)
        gate.set()
        results = await asyncio.gather(first, second)
        states = [r for r in results if not isinstance(r, Exception)]
        errors = [r for r in results if isinstance(r, TelegramConnectionError)]
        assert len(states) == 1, results
        assert len(errors) == 1
        assert errors[0].code == "bot_already_connected"
        assert sum(1 for c in FakeTelegram.calls if c[0] == "set_webhook") == 1

        cfg_a = await _config(session_factory, agent_a)
        cfg_b = await _config(session_factory, agent_b)
        assert (cfg_a is None) != (cfg_b is None)
        winner = cfg_a or cfg_b
        assert winner is not None
        assert winner.bot_telegram_id == BOT_A.bot_id
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(winner.id),
            "secret": winner.webhook_secret_token,
            "token": TOKEN_A,
        }

    async def test_concurrent_connect_same_agent_serialized_consistent_final_state(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)

        async def run(token):
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                return await service.connect(agent_id, token)

        results = await asyncio.gather(
            run(TOKEN_A), run(TOKEN_B), return_exceptions=True
        )
        assert all(not isinstance(r, Exception) for r in results), results
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation is None
        assert row.webhook_status == "configured"
        assert row.is_active is True
        final_token = decrypt_value(row.bot_token_encrypted)
        assert final_token in (TOKEN_A, TOKEN_B)
        final_bot_id = BOT_A.bot_id if final_token == TOKEN_A else BOT_B.bot_id
        assert row.bot_telegram_id == final_bot_id
        # В Telegram остаётся ровно один webhook — финального бота, с секретом из БД.
        assert list(FakeTelegram.webhooks.keys()) == [final_bot_id]
        assert FakeTelegram.webhooks[final_bot_id] == {
            "url": expected_webhook_url(row.id),
            "secret": row.webhook_secret_token,
            "token": final_token,
        }
        # Старый бот (если он был первым) получил deleteWebhook.
        loser = TOKEN_B if final_token == TOKEN_A else TOKEN_A
        assert ("delete_webhook", loser) in FakeTelegram.calls
        assert await _jobs(session_factory) == []

    async def test_reconnect_waits_for_disconnect_and_keeps_new_webhook(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            await service.connect(agent_id, TOKEN_A)
        gate = asyncio.Event()
        FakeTelegram.delete_webhook_gates[TOKEN_A] = gate
        FakeTelegram.calls = []

        async def run_disconnect():
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                return await service.disconnect(agent_id)

        async def run_connect():
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                return await service.connect(agent_id, TOKEN_A2)

        disconnect_task = asyncio.create_task(run_disconnect())
        for _ in range(50):
            if ("delete_webhook", TOKEN_A) in FakeTelegram.calls:
                break
            await asyncio.sleep(0.02)
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        connect_task = asyncio.create_task(run_connect())
        await asyncio.sleep(0.05)
        # connect ждёт locks, пока disconnect не завершит снятие и удаление.
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)
        gate.set()
        disconnected, connected = await asyncio.gather(disconnect_task, connect_task)
        assert disconnected.status == "not_connected"
        assert connected.status == "active"
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A2
        assert row.bot_telegram_id == BOT_A.bot_id
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(row.id),
            "secret": row.webhook_secret_token,
            "token": TOKEN_A2,
        }
        call_names = [(c[0], c[1]) for c in FakeTelegram.calls]
        assert call_names.index(("delete_webhook", TOKEN_A)) < call_names.index(
            ("set_webhook", TOKEN_A2)
        )
        assert await _jobs(session_factory) == []

    async def test_concurrent_disconnect_and_retry_webhook_serialize(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            await service.connect(agent_id, TOKEN_A)

        async def disconnect():
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                return await service.disconnect(agent_id)

        async def retry():
            async with session_factory() as session:
                service = TelegramConnectionService(session, user.customer_id, user)
                try:
                    return await service.configure_webhook(agent_id)
                except TelegramConnectionError as exc:
                    return exc

        r1, r2 = await asyncio.gather(disconnect(), retry())
        if isinstance(r2, TelegramConnectionError):
            assert r2.code == "not_connected"
            row = await _config(session_factory, agent_id)
            assert row is None
            assert FakeTelegram.webhooks == {}
        else:
            # retry прошёл первым, затем disconnect снял webhook.
            assert r1.status == "not_connected"
            assert r2.status == "active"
            row = await _config(session_factory, agent_id)
            assert row is None
            assert FakeTelegram.webhooks == {}

    async def test_connect_does_not_wait_for_hung_foreign_cleanup_jobs(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        # Задания других организаций/ботов, чьи deleteWebhook «зависли».
        FakeTelegram.delete_webhook_gates[TOKEN_A] = asyncio.Event()
        FakeTelegram.delete_webhook_gates[TOKEN_C] = asyncio.Event()
        async with session_factory() as session:
            session.add_all(
                [
                    TelegramWebhookRemoval(
                        customer_id=uuid4(),
                        source_config_id=uuid4(),
                        bot_telegram_id=BOT_A.bot_id,
                        bot_token_encrypted=encrypt_value(TOKEN_A),
                        reason="replace",
                        attempts=1,
                    ),
                    TelegramWebhookRemoval(
                        customer_id=uuid4(),
                        source_config_id=uuid4(),
                        bot_telegram_id=BOT_C.bot_id,
                        bot_token_encrypted=encrypt_value(TOKEN_C),
                        reason="replace",
                        attempts=1,
                    ),
                ]
            )
            await session.commit()

        FakeTelegram.calls = []
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await asyncio.wait_for(
                service.connect(agent_id, TOKEN_B), timeout=2.0
            )
        assert state.status == "active"
        assert ("set_webhook", TOKEN_B) in FakeTelegram.calls
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert ("delete_webhook", TOKEN_C) not in FakeTelegram.calls
        # Задания не обрабатывались в HTTP-запросе и остались в очереди.
        jobs = await _jobs(session_factory)
        assert len(jobs) == 2
        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.bot_telegram_id == BOT_B.bot_id
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == row.webhook_secret_token


class TestTransactionFailureRecovery:
    async def test_final_commit_failure_after_setwebhook_keeps_updates_and_recovers(
        self, api_client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            original_commit = service._commit

            async def flaky_commit(operation: str):
                if operation == "connect_result":
                    await session.rollback()
                    raise TelegramConnectionError(
                        503,
                        "storage_error",
                        "Не удалось сохранить настройки подключения. Попробуйте ещё раз.",
                    )
                await original_commit(operation)

            monkeypatch.setattr(service, "_commit", flaky_commit)
            with pytest.raises(TelegramConnectionError) as exc:
                await service.connect(agent_id, TOKEN_A)
            assert exc.value.code == "storage_error"
            assert TOKEN_A not in exc.value.message

        row = await _config(session_factory, agent_id)
        assert row is not None
        # Durable intent остался в БД, а webhook в Telegram уже установлен.
        assert row.webhook_status == "pending"
        assert row.is_active is False
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert FakeTelegram.webhooks[BOT_A.bot_id] == {
            "url": expected_webhook_url(row.id),
            "secret": row.webhook_secret_token,
            "token": TOKEN_A,
        }

        state = api_client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["status"] == "pending"
        assert state["is_active"] is False

        # Обновление, пришедшее до финального commit, не теряется.
        handled: list[dict] = []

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
            handled.append(
                {"config_id": bot_config.id, "bot_token": bot_token, "text": text}
            )

        monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
        accepted = _webhook_post(
            api_client, row.id, row.webhook_secret_token or "", update_id=1
        )
        assert accepted.status_code == 200
        assert len(handled) == 1 and handled[0]["bot_token"] == TOKEN_A

        # Явная проверка восстанавливает активное состояние.
        verified = api_client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "active"
        assert verified.json()["webhook"]["verified"] is True
        recovered = await _config(session_factory, agent_id)
        assert recovered is not None
        assert recovered.webhook_status == "configured"
        assert recovered.is_active is True
        assert recovered.webhook_verified_at is not None

    async def test_replacement_final_commit_failure_keeps_pending_and_both_secrets(
        self, api_client, session_factory, monkeypatch
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            await service.connect(agent_id, TOKEN_A)
        initial = await _config(session_factory, agent_id)
        assert initial is not None
        active_secret = initial.webhook_secret_token
        assert active_secret

        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            original_commit = service._commit

            async def flaky_commit(operation: str):
                if operation == "replace_result":
                    await session.rollback()
                    raise TelegramConnectionError(
                        503,
                        "storage_error",
                        "Не удалось сохранить настройки подключения. Попробуйте ещё раз.",
                    )
                await original_commit(operation)

            monkeypatch.setattr(service, "_commit", flaky_commit)
            with pytest.raises(TelegramConnectionError):
                await service.connect(agent_id, TOKEN_B)

        row = await _config(session_factory, agent_id)
        assert row is not None
        assert row.pending_operation == "replace"
        assert row.bot_telegram_id == BOT_A.bot_id
        assert decrypt_value(row.bot_token_encrypted) == TOKEN_A
        assert row.pending_bot_telegram_id == BOT_B.bot_id
        assert row.pending_bot_token_encrypted is not None
        assert decrypt_value(row.pending_bot_token_encrypted) == TOKEN_B
        pending_secret = row.pending_webhook_secret_token
        assert pending_secret and pending_secret != active_secret
        # Новый webhook установлен в Telegram, старый снят до падения commit.
        assert FakeTelegram.webhooks[BOT_B.bot_id]["secret"] == pending_secret
        assert BOT_A.bot_id not in FakeTelegram.webhooks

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
        state = api_client.get(_url(agent_id), headers=_headers(user)).json()
        assert state["status"] == "pending"
        # Pending-секрет нового бота и активный секрет старого принимаются.
        assert (
            _webhook_post(api_client, row.id, pending_secret, update_id=10).status_code
            == 200
        )
        assert (
            _webhook_post(api_client, row.id, active_secret, update_id=11).status_code
            == 200
        )
        assert handled == [TOKEN_B, TOKEN_A]

        verified = api_client.post(
            _url(agent_id, "connection/webhook/verify"), headers=_headers(user)
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["status"] == "active"
        assert body["bot"]["bot_id"] == BOT_B.bot_id
        promoted = await _config(session_factory, agent_id)
        assert promoted is not None
        assert promoted.pending_operation is None
        assert promoted.bot_telegram_id == BOT_B.bot_id
        assert decrypt_value(promoted.bot_token_encrypted) == TOKEN_B
        assert promoted.webhook_secret_token == pending_secret
        assert (
            _webhook_post(api_client, row.id, active_secret, update_id=12).status_code
            == 403
        )
        assert (
            _webhook_post(api_client, row.id, pending_secret, update_id=13).status_code
            == 200
        )

    async def test_disconnect_commit_failure_after_webhook_removed_is_retryable(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            await service.connect(agent_id, TOKEN_A)
        assert BOT_A.bot_id in FakeTelegram.webhooks

        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            original_commit = service._commit

            async def flaky_commit(operation: str):
                if operation == "disconnect_delete":
                    await session.rollback()
                    raise TelegramConnectionError(
                        503,
                        "storage_error",
                        "Не удалось сохранить настройки подключения. Попробуйте ещё раз.",
                    )
                await original_commit(operation)

            monkeypatch_attr = flaky_commit
            service._commit = monkeypatch_attr  # type: ignore[method-assign]
            with pytest.raises(TelegramConnectionError) as exc:
                await service.disconnect(agent_id)
            assert exc.value.code == "storage_error"

        # Webhook уже снят в Telegram, но строка в БД осталась (stale active);
        # повторное отключение идемпотентно снимает webhook и удаляет строку.
        assert BOT_A.bot_id not in FakeTelegram.webhooks
        row = await _config(session_factory, agent_id)
        assert row is not None
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            state = await service.disconnect(agent_id)
        assert state.status == "not_connected"
        assert await _config(session_factory, agent_id) is None

    async def test_setwebhook_transient_error_during_replacement_keeps_old_webhook(
        self, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            await service.connect(agent_id, TOKEN_A)
        before = await _config(session_factory, agent_id)
        assert before is not None
        FakeTelegram.set_webhook_errors[TOKEN_B] = TelegramApiError(
            "webhook_rejected", "Telegram отклонил webhook."
        )
        async with session_factory() as session:
            service = TelegramConnectionService(session, user.customer_id, user)
            with pytest.raises(TelegramConnectionError):
                await service.connect(agent_id, TOKEN_B)
        after = await _config(session_factory, agent_id)
        assert after is not None
        assert decrypt_value(after.bot_token_encrypted) == TOKEN_A
        assert after.webhook_secret_token == before.webhook_secret_token
        assert after.bot_telegram_id == BOT_A.bot_id
        assert after.pending_operation is None
        assert (
            FakeTelegram.webhooks[BOT_A.bot_id]["secret"] == before.webhook_secret_token
        )
        assert BOT_B.bot_id not in FakeTelegram.webhooks
