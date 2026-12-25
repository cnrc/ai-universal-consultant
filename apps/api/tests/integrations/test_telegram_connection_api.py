"""Подключение Telegram-бота через админ-панель: API на реальной БД.

Telegram Bot API подменён фейком (``FakeTelegram``): проверяем наш код —
шифрование, masked state, tenant isolation, обработку ошибок и отсутствие
токена в ответах и логах.
"""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import settings
from app.core.crypto import decrypt_value
from app.core.security import create_access_token
from app.integrations.telegram.client import TelegramApiError, TelegramBotInfo
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import TelegramBotConfig

pytestmark = pytest.mark.integration

TOKEN_A = "111111111:AAH_tokenA_0123456789abcdefghijklmnop"
TOKEN_B = "222222222:AAH_tokenB_0123456789abcdefghijklmnop"
TOKEN_C = "333333333:AAH_tokenC_0123456789abcdefghijklmnop"
BOTS = {
    TOKEN_A: TelegramBotInfo(111111111, "bot_a", "Bot A"),
    TOKEN_B: TelegramBotInfo(222222222, "bot_b", "Bot B"),
    TOKEN_C: TelegramBotInfo(333333333, "bot_c", "Bot C"),
}


class FakeTelegram:
    """Заменяет TelegramClient; фиксирует вызовы с токеном."""

    calls: list[tuple[str, str]] = []
    webhook_error: TelegramApiError | None = None
    last_webhook: tuple[str, str] | None = None

    def __init__(self, token: str) -> None:
        self._token = token

    async def get_me(self) -> TelegramBotInfo:
        FakeTelegram.calls.append(("get_me", self._token))
        if self._token not in BOTS:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        return BOTS[self._token]

    async def set_webhook_checked(self, url: str, secret_token: str) -> None:
        FakeTelegram.calls.append(("set_webhook", self._token))
        FakeTelegram.last_webhook = (url, secret_token)
        if FakeTelegram.webhook_error is not None:
            raise FakeTelegram.webhook_error

    async def delete_webhook(self) -> None:
        FakeTelegram.calls.append(("delete_webhook", self._token))

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    FakeTelegram.calls = []
    FakeTelegram.webhook_error = None
    FakeTelegram.last_webhook = None
    monkeypatch.setattr("app.services.telegram_connection.TelegramClient", FakeTelegram)
    monkeypatch.setattr(
        settings, "TELEGRAM_WEBHOOK_BASE_URL", "https://app.example.com"
    )


@pytest.fixture
def client(api_client: TestClient) -> TestClient:
    return api_client


def _headers(user: User) -> dict:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_tenant(session_factory, role: str = "admin", agents: int = 1):
    async with session_factory() as session:
        tenant = CustomerAccount(id=uuid4(), name=f"Tenant {uuid4()}")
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
            agent = Agent(id=uuid4(), customer_id=tenant.id, name=f"Agent {i}")
            session.add(agent)
            agent_ids.append(agent.id)
        await session.commit()
        return user, agent_ids


def _url(agent_id, suffix="connection") -> str:
    return f"/api/v1/telegram/agents/{agent_id}/{suffix}"


async def _config(session_factory, agent_id) -> TelegramBotConfig | None:
    async with session_factory() as session:
        res = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        cfg: TelegramBotConfig | None = res.scalar_one_or_none()
        return cfg


@pytest.mark.asyncio
class TestConnect:
    async def test_connects_without_env_and_returns_masked_state(
        self, client, session_factory, capsys
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "active"
        assert body["bot"] == {
            "bot_id": 111111111,
            "username": "bot_a",
            "first_name": "Bot A",
        }
        assert body["token_masked"].startswith("111111111:")
        assert body["webhook"]["status"] == "configured"
        assert body["webhook"]["last_error"] is None

        # полный токен и webhook secret не в ответе
        raw = resp.text
        assert TOKEN_A not in raw
        assert TOKEN_A.split(":")[1] not in raw
        assert "bot_token_encrypted" not in raw and "secret" not in raw

        # хранится зашифрованно
        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and TOKEN_A.encode() not in bytes(
            cfg.bot_token_encrypted
        )
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert cfg.is_active is True and cfg.bot_telegram_id == 111111111

        # webhook ушёл на правильный адрес с секретом из БД
        assert FakeTelegram.last_webhook is not None
        url, secret = FakeTelegram.last_webhook
        assert url == f"https://app.example.com/api/v1/telegram/webhook/{cfg.id}"
        assert secret == cfg.webhook_secret_token and secret not in raw

        # токен не попал в stdout-логи
        captured = capsys.readouterr()
        assert TOKEN_A not in captured.out + captured.err

        # GET отдаёт то же masked state
        got = client.get(_url(agent_id), headers=_headers(user))
        assert got.status_code == 200 and got.json()["status"] == "active"
        assert TOKEN_A not in got.text

    async def test_invalid_token_is_rejected_before_saving(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        bad = "999999999:AAH_unknown_0123456789abcdefghijklmn"
        resp = client.put(
            _url(agent_id), json={"bot_token": bad}, headers=_headers(user)
        )
        assert resp.status_code == 422
        assert bad not in resp.text
        assert await _config(session_factory, agent_id) is None
        assert ("set_webhook", bad) not in FakeTelegram.calls

    async def test_malformed_token_not_echoed_and_telegram_not_called(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        junk = "not-a-token-" + "x" * 200
        resp = client.put(
            _url(agent_id), json={"bot_token": junk}, headers=_headers(user)
        )
        assert resp.status_code == 422
        assert junk not in resp.text and "x" * 50 not in resp.text
        assert FakeTelegram.calls == []
        assert await _config(session_factory, agent_id) is None

    async def test_missing_token_field(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.put(_url(agent_id), json={}, headers=_headers(user))
        assert resp.status_code == 422

    async def test_check_does_not_store(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.post(
            _url(agent_id, "connection/check"),
            json={"bot_token": TOKEN_A},
            headers=_headers(user),
        )
        assert resp.status_code == 200
        assert resp.json()["bot"]["username"] == "bot_a"
        assert TOKEN_A not in resp.text
        assert await _config(session_factory, agent_id) is None
        assert all(c[0] == "get_me" for c in FakeTelegram.calls)

    async def test_webhook_failure_is_saved_and_retry_works(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        FakeTelegram.webhook_error = TelegramApiError(
            "webhook_host_unreachable", "Telegram не смог найти адрес приложения."
        )
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "webhook_error" and body["is_active"] is False
        assert body["webhook"]["status"] == "error"
        assert "найти адрес" in body["webhook"]["last_error"]
        assert body["bot"]["username"] == "bot_a"  # бот показан, токен сохранён

        FakeTelegram.webhook_error = None
        retry = client.post(
            _url(agent_id, "connection/webhook"), headers=_headers(user)
        )
        assert retry.status_code == 200
        assert retry.json()["status"] == "active"
        assert retry.json()["webhook"]["last_error"] is None

    async def test_non_https_base_url_gives_clear_error_without_calling_telegram(
        self, client, session_factory, monkeypatch
    ):
        monkeypatch.setattr(
            settings, "TELEGRAM_WEBHOOK_BASE_URL", "http://localhost:3000"
        )
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user)
        )
        body = resp.json()
        assert body["status"] == "webhook_error"
        assert "HTTPS" in body["webhook"]["last_error"]
        assert not any(c[0] == "set_webhook" for c in FakeTelegram.calls)


@pytest.mark.asyncio
class TestReplaceAndDisconnect:
    async def test_replace_with_other_bot_removes_old_webhook(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        cfg_before = await _config(session_factory, agent_id)

        resp = client.put(
            _url(agent_id), json={"bot_token": TOKEN_B}, headers=_headers(user)
        )
        assert resp.status_code == 200
        assert resp.json()["bot"]["username"] == "bot_b"

        cfg = await _config(session_factory, agent_id)
        assert cfg is not None and cfg_before is not None
        assert cfg.id == cfg_before.id
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_B
        assert cfg.webhook_secret_token != cfg_before.webhook_secret_token
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        assert ("delete_webhook", TOKEN_B) not in FakeTelegram.calls

    async def test_replace_with_same_bot_keeps_its_webhook(
        self, client, session_factory
    ):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        # тот же бот (например, токен перевыпущен): webhook снимать нельзя
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        assert not any(c[0] == "delete_webhook" for c in FakeTelegram.calls)

    async def test_disconnect_removes_token_and_webhook(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        resp = client.delete(_url(agent_id), headers=_headers(user))
        assert resp.status_code == 200
        assert resp.json()["status"] == "not_connected"
        assert await _config(session_factory, agent_id) is None
        assert ("delete_webhook", TOKEN_A) in FakeTelegram.calls
        # повторное отключение идемпотентно
        assert client.delete(_url(agent_id), headers=_headers(user)).status_code == 200

    async def test_deleting_agent_removes_bot_config(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        async with session_factory() as session:
            await session.execute(
                text("DELETE FROM agent WHERE id = :i"), {"i": agent_id}
            )
            await session.commit()
        assert await _config(session_factory, agent_id) is None


@pytest.mark.asyncio
class TestIsolationAndAccess:
    async def test_bot_cannot_be_connected_to_two_agents(self, client, session_factory):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, (agent_b,) = await _seed_tenant(session_factory)
        assert (
            client.put(
                _url(agent_a), json={"bot_token": TOKEN_A}, headers=_headers(user_a)
            ).status_code
            == 200
        )

        # другая организация
        resp = client.put(
            _url(agent_b), json={"bot_token": TOKEN_A}, headers=_headers(user_b)
        )
        assert resp.status_code == 409
        assert (
            str(agent_a) not in resp.text and str(user_a.customer_id) not in resp.text
        )
        assert await _config(session_factory, agent_b) is None
        # проверка токена тоже сообщает, что бот занят
        chk = client.post(
            _url(agent_b, "connection/check"),
            json={"bot_token": TOKEN_A},
            headers=_headers(user_b),
        )
        assert chk.status_code == 409

    async def test_other_tenant_agent_is_404_for_every_endpoint(
        self, client, session_factory
    ):
        user_a, (agent_a,) = await _seed_tenant(session_factory)
        user_b, _ = await _seed_tenant(session_factory)
        client.put(_url(agent_a), json={"bot_token": TOKEN_A}, headers=_headers(user_a))
        h = _headers(user_b)
        body = {"bot_token": TOKEN_B}
        assert client.get(_url(agent_a), headers=h).status_code == 404
        assert client.put(_url(agent_a), json=body, headers=h).status_code == 404
        assert (
            client.post(
                _url(agent_a, "connection/check"), json=body, headers=h
            ).status_code
            == 404
        )
        assert (
            client.post(_url(agent_a, "connection/webhook"), headers=h).status_code
            == 404
        )
        assert client.delete(_url(agent_a), headers=h).status_code == 404
        # чужая настройка не пострадала
        cfg = await _config(session_factory, agent_a)
        assert cfg is not None
        assert decrypt_value(cfg.bot_token_encrypted) == TOKEN_A
        assert not any(c[1] == TOKEN_B for c in FakeTelegram.calls)

    async def test_manager_without_capability_gets_403(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory, role="manager")
        h = _headers(user)
        assert client.get(_url(agent_id), headers=h).status_code == 403
        assert (
            client.put(
                _url(agent_id), json={"bot_token": TOKEN_A}, headers=h
            ).status_code
            == 403
        )
        assert FakeTelegram.calls == []

    async def test_unauthenticated(self, client, session_factory):
        _, (agent_id,) = await _seed_tenant(session_factory)
        assert client.get(_url(agent_id)).status_code == 401

    async def test_state_for_not_connected_agent(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        resp = client.get(_url(agent_id), headers=_headers(user))
        assert resp.status_code == 200
        assert resp.json()["status"] == "not_connected"
        assert resp.json()["bot"] is None and resp.json()["token_masked"] is None
        # настроить webhook без подключения нельзя
        assert (
            client.post(
                _url(agent_id, "connection/webhook"), headers=_headers(user)
            ).status_code
            == 404
        )

    async def test_response_schema_has_no_secret_fields(self, client, session_factory):
        user, (agent_id,) = await _seed_tenant(session_factory)
        client.put(_url(agent_id), json={"bot_token": TOKEN_A}, headers=_headers(user))
        keys = set()

        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    keys.add(k)
                    walk(v)

        walk(json.loads(client.get(_url(agent_id), headers=_headers(user)).text))
        assert not {
            k
            for k in keys
            if "token_encrypted" in k or "secret" in k or k == "bot_token"
        }
