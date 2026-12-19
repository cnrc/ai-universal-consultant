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


class TestErrorMappingOrderAndClassification:
    @pytest.mark.parametrize(
        "status,description,code",
        [
            (
                500,
                "Bad Request: bad webhook: HTTPS url must be provided",
                "telegram_unavailable",
            ),
            (502, "HTTPS url must be provided", "telegram_unavailable"),
            (503, "port 1234 is not supported", "telegram_unavailable"),
            (429, "HTTPS url must be provided", "rate_limited"),
            (409, "SSL error / port", "conflict"),
            (401, "HTTPS url must be provided", "invalid_token"),
            (403, "Forbidden", "invalid_token"),
            (
                400,
                "Bad Request: bad webhook: HTTPS url must be provided",
                "webhook_https_required",
            ),
        ],
    )
    async def test_transport_and_auth_errors_win_over_setwebhook_text(
        self, client, mock_http_client, status, description, code
    ):
        mock_http_client.post.return_value = _resp(
            status, {"ok": False, "error_code": status, "description": description}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.set_webhook_checked("https://example.com/hook", "secret")
        assert exc.value.code == code
        assert description not in exc.value.user_message

    @pytest.mark.parametrize(
        "code,status,description,temporary",
        [
            ("telegram_unavailable", 500, "HTTPS url", True),
            ("rate_limited", 429, "HTTPS url", True),
            ("telegram_unavailable", 503, "port 80", True),
            ("invalid_token", 401, "HTTPS url", False),
            ("conflict", 409, "SSL error", False),
            ("webhook_https_required", 400, "HTTPS url must be provided", False),
            ("webhook_host_unreachable", 400, "Failed to resolve host", False),
            ("webhook_certificate_invalid", 400, "SSL error", False),
            ("webhook_port_unsupported", 400, "port 8080", False),
            ("webhook_rejected", 400, "something else", False),
        ],
    )
    async def test_temporary_flag_and_setwebhook_400_mapping(
        self, client, mock_http_client, code, status, description, temporary
    ):
        mock_http_client.post.return_value = _resp(
            status, {"ok": False, "description": description}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.set_webhook_checked("https://example.com/hook", "secret")
        assert exc.value.code == code
        assert exc.value.temporary is temporary

    async def test_network_errors_are_temporary(self, client, mock_http_client):
        mock_http_client.post.side_effect = httpx.ReadTimeout("timeout")
        with pytest.raises(TelegramApiError) as exc:
            await client.get_webhook_info()
        assert exc.value.code == "network_timeout"
        assert exc.value.temporary is True
        mock_http_client.post.side_effect = httpx.ConnectError("boom")
        with pytest.raises(TelegramApiError) as exc:
            await client.get_webhook_info()
        assert exc.value.code == "network_error"
        assert exc.value.temporary is True


class TestStrictResultValidation:
    @pytest.mark.parametrize("result", [False, None, "ok", 1, {}])
    async def test_set_webhook_checked_requires_result_true(
        self, client, mock_http_client, result
    ):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": result})
        with pytest.raises(TelegramApiError) as exc:
            await client.set_webhook_checked("https://example.com/hook", "secret")
        assert exc.value.code == "telegram_unexpected_response"
        assert exc.value.temporary is False
        assert "example.com" not in exc.value.user_message

    @pytest.mark.parametrize("result", [False, None, "ok", {}])
    async def test_delete_webhook_requires_result_true(
        self, client, mock_http_client, result
    ):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": result})
        with pytest.raises(TelegramApiError) as exc:
            await client.delete_webhook()
        assert exc.value.code == "telegram_unexpected_response"

    async def test_set_webhook_legacy_bool_checks_result_true(
        self, client, mock_http_client
    ):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": False})
        assert await client.set_webhook(url="https://example.com/hook") is False
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        assert await client.set_webhook(url="https://example.com/hook") is True

    @pytest.mark.parametrize(
        "result",
        [
            None,
            [],
            "text",
            {},
            {"id": 1},
            {"id": 1, "is_bot": "true"},
            {"id": 1, "is_bot": 1},
            {"id": 1, "is_bot": True, "first_name": 5},
            {"id": 1, "is_bot": True, "username": 5},
            {"id": "1", "is_bot": True, "first_name": "x"},
            {"id": True, "is_bot": True, "first_name": "x"},
            {"id": 0, "is_bot": True, "first_name": "x"},
            {"id": -5, "is_bot": True, "first_name": "x"},
        ],
    )
    async def test_get_me_rejects_malformed_results(
        self, client, mock_http_client, result
    ):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": result})
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "telegram_unexpected_response"

    async def test_get_me_missing_is_bot_is_not_silently_true(
        self, client, mock_http_client
    ):
        # Раньше is_bot default=True пропускал ответ без is_bot.
        mock_http_client.post.return_value = _resp(
            200, {"ok": True, "result": {"id": 123, "first_name": "Bot"}}
        )
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "telegram_unexpected_response"

    async def test_get_me_accepts_minimal_valid_bot_without_first_name(
        self, client, mock_http_client
    ):
        mock_http_client.post.return_value = _resp(
            200, {"ok": True, "result": {"id": 123, "is_bot": True}}
        )
        info = await client.get_me()
        assert info.bot_id == 123
        assert info.first_name == ""
        assert info.username is None

    @pytest.mark.parametrize(
        "body",
        [
            "not-json",
            "<html>ok</html>",
            {"ok": False, "description": "Bad"},
            {"ok": "true", "result": {}},
            [],
        ],
    )
    async def test_malformed_200_response_is_unexpected_error(
        self, client, mock_http_client, body
    ):
        mock_http_client.post.return_value = _resp(200, body)
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "telegram_unexpected_response"

    async def test_ok_true_with_non_200_is_unexpected(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(202, {"ok": True, "result": {}})
        with pytest.raises(TelegramApiError) as exc:
            await client.get_me()
        assert exc.value.code == "telegram_unexpected_response"

    async def test_get_webhook_info_success_and_malformed(
        self, client, mock_http_client
    ):
        mock_http_client.post.return_value = _resp(
            200,
            {
                "ok": True,
                "result": {
                    "url": "https://example.com/hook",
                    "pending_update_count": 3,
                    "last_error_message": "raw telegram text",
                },
            },
        )
        info = await client.get_webhook_info()
        assert info.url == "https://example.com/hook"
        assert info.pending_update_count == 3
        assert mock_http_client.post.call_args[0][0].endswith("/getWebhookInfo")

        mock_http_client.post.return_value = _resp(
            200, {"ok": True, "result": {"url": ""}}
        )
        empty = await client.get_webhook_info()
        assert empty.url == ""
        assert empty.pending_update_count == 0

        for bad in (None, {}, {"url": 123}, {"url": None}, "x"):
            mock_http_client.post.return_value = _resp(200, {"ok": True, "result": bad})
            with pytest.raises(TelegramApiError) as exc:
                await client.get_webhook_info()
            assert exc.value.code == "telegram_unexpected_response"

    async def test_send_message_requires_dict_result(self, client, mock_http_client):
        mock_http_client.post.return_value = _resp(200, {"ok": True, "result": True})
        assert await client.send_message(123, "hi") is False
