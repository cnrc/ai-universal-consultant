import httpx
from app.core.http_client import http_clients
from app.core.logging import get_logger
from app.core.timing import timed

logger = get_logger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramClient:
    def __init__(self, bot_token: str) -> None:
        self._base_url = f"{TELEGRAM_API_BASE}/bot{bot_token}"

    @property
    def _client(self) -> httpx.AsyncClient:
        """Общий HTTP-клиент из пула."""
        return http_clients.telegram_client

    async def send_message(self, chat_id: int, text: str) -> bool:
        """Отправить сообщение в Telegram чат."""
        url = f"{self._base_url}/sendMessage"
        payload: dict = {"chat_id": chat_id, "text": text}
        try:
            async with timed("telegram_send_message"):
                response = await self._client.post(url, json=payload)
                response.raise_for_status()
            return True
        except httpx.HTTPStatusError as exc:
            logger.error(
                "telegram_send_message_error",
                chat_id=chat_id,
                status_code=exc.response.status_code,
                response_text=exc.response.text,
            )
        except httpx.RequestError as exc:
            logger.error(
                "telegram_send_message_network_error",
                chat_id=chat_id,
                error=str(exc),
            )
        return False

    async def set_webhook(self, url: str, secret_token: str | None = None) -> bool:
        """Установить webhook для бота."""
        webhook_url = f"{self._base_url}/setWebhook"
        payload: dict = {"url": url}
        if secret_token:
            payload["secret_token"] = secret_token
        try:
            response = await self._client.post(webhook_url, json=payload)
            response.raise_for_status()
            return True
        except (httpx.RequestError, httpx.HTTPError):
            logger.error("telegram_set_webhook_error", url=url)
            return False

    async def close(self) -> None:
        """Клиент общий, закрывается в lifespan."""
        pass
