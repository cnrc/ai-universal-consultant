from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.integrations.telegram.client import TelegramClient

pytestmark = pytest.mark.unit


@pytest.fixture
def client() -> TelegramClient:
    return TelegramClient("test:token")


class TestTelegramClient:
    async def test_send_message_success(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        with patch.object(client._client, "post", return_value=mock_resp):
            result = await client.send_message(chat_id=123, text="Hello")

        assert result is True

    async def test_send_message_http_error(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.status_code = 400
        mock_resp.text = "Bad Request"
        mock_resp.raise_for_status = MagicMock(
            side_effect=httpx.HTTPStatusError(
                "error",
                request=MagicMock(),
                response=MagicMock(),
            )
        )

        with patch.object(client._client, "post", return_value=mock_resp):
            result = await client.send_message(chat_id=123, text="Hello")

        assert result is False

    async def test_send_message_network_error(self, client: TelegramClient):
        with patch.object(
            client._client,
            "post",
            side_effect=httpx.RequestError("connection error"),
        ):
            result = await client.send_message(chat_id=123, text="Hello")

        assert result is False

    async def test_send_message_with_markdown(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        with patch.object(client._client, "post", return_value=mock_resp) as mock_post:
            result = await client.send_message(
                chat_id=123,
                text="*bold* text",
                parse_mode="Markdown",
            )

        assert result is True
        call_kwargs = mock_post.call_args[1]
        assert call_kwargs["json"]["parse_mode"] == "Markdown"
        assert call_kwargs["json"]["chat_id"] == 123

    async def test_set_webhook_success(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        with patch.object(client._client, "post", return_value=mock_resp) as mock_post:
            result = await client.set_webhook(url="https://example.com/webhook")

        assert result is True
        assert mock_post.call_args[1]["json"]["url"] == ("https://example.com/webhook")

    async def test_set_webhook_with_secret(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        with patch.object(client._client, "post", return_value=mock_resp) as mock_post:
            result = await client.set_webhook(
                url="https://example.com/webhook",
                secret_token="s3cr3t",
            )

        assert result is True
        assert mock_post.call_args[1]["json"]["secret_token"] == ("s3cr3t")

    async def test_set_webhook_http_error(self, client: TelegramClient):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock(
            side_effect=httpx.HTTPStatusError(
                "error",
                request=MagicMock(),
                response=MagicMock(),
            )
        )

        with patch.object(client._client, "post", return_value=mock_resp):
            result = await client.set_webhook(url="https://example.com/webhook")

        assert result is False
