from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.integrations.telegram.client import TelegramClient
from typing import Generator

pytestmark = pytest.mark.unit


@pytest.fixture
def mock_http_client():
    return AsyncMock(spec=httpx.AsyncClient)


@pytest.fixture
def client(mock_http_client) -> Generator[TelegramClient, None, None]:
    with patch("app.integrations.telegram.client.http_clients") as mock_mgr:
        mock_mgr.telegram_client = mock_http_client
        c = TelegramClient("test:token")
        yield c


class TestTelegramClient:
    async def test_send_message_success(self, client: TelegramClient, mock_http_client):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        mock_http_client.post.return_value = mock_resp
        result = await client.send_message(chat_id=123, text="Hello")

        assert result is True

    async def test_send_message_http_error(
        self, client: TelegramClient, mock_http_client
    ):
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

        mock_http_client.post.return_value = mock_resp
        result = await client.send_message(chat_id=123, text="Hello")

        assert result is False

    async def test_send_message_network_error(
        self, client: TelegramClient, mock_http_client
    ):
        mock_http_client.post.side_effect = httpx.RequestError("connection error")
        result = await client.send_message(chat_id=123, text="Hello")

        assert result is False

    async def test_set_webhook_success(self, client: TelegramClient, mock_http_client):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        mock_http_client.post.return_value = mock_resp
        result = await client.set_webhook(url="https://example.com/webhook")

        assert result is True
        assert mock_http_client.post.call_args[1]["json"]["url"] == (
            "https://example.com/webhook"
        )

    async def test_set_webhook_with_secret(
        self, client: TelegramClient, mock_http_client
    ):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.status_code = 200

        mock_http_client.post.return_value = mock_resp
        result = await client.set_webhook(
            url="https://example.com/webhook",
            secret_token="s3cr3t",
        )

        assert result is True
        assert mock_http_client.post.call_args[1]["json"]["secret_token"] == ("s3cr3t")

    async def test_set_webhook_http_error(
        self, client: TelegramClient, mock_http_client
    ):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock(
            side_effect=httpx.HTTPStatusError(
                "error",
                request=MagicMock(),
                response=MagicMock(),
            )
        )

        mock_http_client.post.return_value = mock_resp
        result = await client.set_webhook(url="https://example.com/webhook")

        assert result is False
