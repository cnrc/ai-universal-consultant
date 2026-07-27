import httpx

from app.core.logging import get_logger
from app.core.config import settings

logger = get_logger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_PROXY  = settings.TELEGRAM_PROXY


class TelegramClient:
    def __init__(self, bot_token: str) -> None:
        self._base_url = f"{TELEGRAM_API_BASE}/bot{bot_token}"
        self._client = httpx.AsyncClient(timeout=10, proxy=TELEGRAM_PROXY if TELEGRAM_PROXY else None)

    async def send_message(
        self,
        chat_id: int,
        text: str,
    ) -> bool:
        url = f"{self._base_url}/sendMessage"
        payload: dict = {
            "chat_id": chat_id,
            "text": text,
        }
        try:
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

    async def set_webhook(
        self,
        url: str,
        secret_token: str | None = None,
    ) -> bool:
        webhook_url = f"{self._base_url}/setWebhook"
        payload: dict = {"url": url}
        if secret_token:
            payload["secret_token"] = secret_token
        try:
            response = await self._client.post(webhook_url, json=payload)
            response.raise_for_status()
            return True
        except (httpx.RequestError, httpx.HTTPError):
            logger.error(
                "telegram_set_webhook_error",
                url=url,
            )
            return False

    async def close(self) -> None:
        await self._client.aclose()
