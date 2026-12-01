import logging
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from typing import Generator

from app.integrations.telegram.client import TelegramApiError, TelegramClient

pytestmark = pytest.mark.unit

TOKEN = "123456789:AAH_secretSECRETsecretSECRET-12345"


def _resp(status: int, body: dict | str | None = None) -> httpx.Response:
    if isinstance(body, dict):
        return httpx.Response(status, json=body)
    return httpx.Response(status, text=body or "")


@pytest.fixture
def mock_http_client():
    return AsyncMock(spec=httpx.AsyncClient)


@pytest.fixture
def client(mock_http_client) -> Generator[TelegramClient, None, None]:
    with patch("app.integrations.telegram.client.http_clients") as mock_mgr:
        mock_mgr.telegram_client = mock_http_client
        yield TelegramClient(TOKEN)


class TestSendMessageAndLegacyWebhook:
    async def test_send_message_success(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": {}})
        assert await client.send_message(chat_id=123, text="Hello") is True

    async def test_send_message_http_error(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(
            400, {"ok": False, "description": "Bad Request"}
        )
        assert await client.send_message(chat_id=123, text="Hello") is False

    async def test_send_message_network_error(self, client, mock_http_client):
        mock_http_client.post.side_effect = httpx.RequestError("connection error")
        assert await client.send_message(chat_id=123, text="Hello") is False

    async def test_set_webhook_success(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        assert await client.set_webhook(url="https://example.com/webhook") is True
        assert mock_http_client.post.call_args[1]["json"]["url"] == (
            "https://example.com/webhook"
        )

    async def test_set_webhook_with_secret(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        assert (
            await client.set_webhook(
                url="https://example.com/webhook", secret_token="s3"
            )
            is True
        )
        assert mock_http_client.post.call_args[1]["json"]["secret_token"] == "s3"

    async def test_set_webhook_http_error(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(
            400, {"ok": False, "description": "Bad Request: bad webhook"}
        )
        assert await client.set_webhook(url="https://example.com/webhook") is False


class TestGetMe:
    async def test_returns_bot_info(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(
            200,
            {
                "ok": True,
                "result": {
                    "id": 123456789,
                    "is_bot": True,
                    "first_name": "Shop Bot",
                    "username": "shop_bot",
                },
            },
        )
        info = await client.get_me()
        assert (info.bot_id, info.username, info.first_name) == (
            123456789,
            "shop_bot",
            "Shop Bot",
        )
        assert mock_http_client.post.call_args[0][0].endswith("/getMe")

    @pytest.mark.parametrize("status", [401, 404])
    async def test_invalid_token(self, client, mock_http_client, status):
        mock_http_client.post.return_value = _resp(
            status, {"ok": False, "description": "Unauthorized"}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "invalid_token"

    async def test_not_a_bot(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(
            200, {"ok": True, "result": {"id": 1, "is_bot": False, "first_name": "x"}}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "not_a_bot"

    async def test_rate_limited_and_5xx(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(429, {"ok": False})
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "rate_limited"
        mock_http_client.post.return_value = _resp(502, "Bad Gateway")
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "telegram_unavailable"

    async def test_timeout_and_network(self, client, mock_http_client):
        mock_http_client.post.side_effect = httpx.ReadTimeout("t")
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "network_timeout"
        mock_http_client.post.side_effect = httpx.ConnectError("c")
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "network_error"


class TestSetWebhookChecked:
    @pytest.mark.parametrize(
        "description,code",
        [
            (
                "Bad Request: bad webhook: HTTPS url must be provided",
                "webhook_https_required",
            ),
            (
                "Bad Request: bad webhook: Failed to resolve host: Name or service not known",
                "webhook_host_unreachable",
            ),
            ("Bad Request: bad webhook: SSL error", "webhook_certificate_invalid"),
            (
                "Bad Request: bad webhook: Webhook can be set up only on ports 80, 88, 443 or 8443",
                "webhook_port_unsupported",
            ),
            ("Bad Request: something else", "webhook_rejected"),
        ],
    )
    async def test_error_mapping(self, client, mock_http_client, description, code):
        mock_http_client.post.return_value = _resp(
            400, {"ok": False, "error_code": 400, "description": description}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.set_webhook_checked("https://x.example/h", "secret")
        assert exc.value.code == code
        # сырой текст Telegram наружу не отдаётся
        assert description not in exc.value.user_message

    async def test_payload(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        await client.set_webhook_checked("https://x.example/h", "secret")
        payload = mock_http_client.post.call_args[1]["json"]
        assert payload["secret_token"] == "secret"
        assert payload["allowed_updates"] == ["message"]

    async def test_delete_webhook(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        await client.delete_webhook()
        assert mock_http_client.post.call_args[0][0].endswith("/deleteWebhook")


class TestTokenNeverLeaks:
    async def test_error_does_not_contain_token_or_url(self, client, mock_http_client):
        # httpx кладёт URL с токеном в текст исключения — он не должен доехать до UI.
        request = httpx.Request("POST", f"https://api.telegram.org/bot{TOKEN}/getMe")
        mock_http_client.post.side_effect = httpx.ConnectError(
            f"failed for {request.url}", request=request
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert TOKEN not in exc.value.user_message
        assert TOKEN not in str(exc.value)
        assert exc.value.__cause__ is None
        assert exc.value.__suppress_context__ is True

    async def test_logs_do_not_contain_token(self, client, mock_http_client, caplog):
        caplog.set_level(logging.DEBUG)
        mock_http_client.post.side_effect = httpx.ConnectError(f"boom {TOKEN}")
        with pytest.raises(TelegramApiError):
            await client.get_me()
        mock_http_client.post.side_effect = None
        mock_http_client.post.return_value = _resp(
            401, {"ok": False, "description": TOKEN}
        )
        with pytest.raises(TelegramApiError):
            await client.get_me()
        assert TOKEN not in caplog.text

    def test_repr_hides_token(self, client):
        assert TOKEN not in repr(client)

    def test_httpx_loggers_do_not_emit_info(self):
        from app.core.logging import setup_logging

        setup_logging()
        assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
        assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
