"""Клиент Telegram Bot API.

Безопасность токена:
- Bot Token входит в URL запроса (``/bot<TOKEN>/method``) — так устроен Telegram
  Bot API. Поэтому ни URL, ни тексты исключений httpx (в них URL попадает целиком)
  нельзя ни логировать, ни возвращать наружу. Новые методы (``get_me``,
  ``set_webhook_checked``, ``delete_webhook``) не используют ``raise_for_status``
  и превращают любую ошибку в ``TelegramApiError`` с заранее заготовленным
  безопасным текстом, а исходное исключение отбрасывается (``from None``).
- Сырой ``description`` из ответа Telegram наружу тоже не отдаётся: пользователь
  видит только фиксированные формулировки по коду ошибки.
"""

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.http_client import http_clients
from app.core.logging import get_logger
from app.core.timing import timed

logger = get_logger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramApiError(Exception):
    """Ошибка обращения к Telegram Bot API с безопасным для UI текстом.

    ``code`` — стабильный машинный код (для UI и тестов), ``user_message`` —
    человекочитаемое описание без токена, URL и сырого ответа Telegram.
    """

    def __init__(self, code: str, user_message: str) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message


@dataclass(frozen=True)
class TelegramBotInfo:
    """Результат ``getMe``: публичные данные бота."""

    bot_id: int
    username: str | None
    first_name: str


def _map_error(method: str, http_status: int, description: str) -> TelegramApiError:
    """Переводит ответ Telegram в безопасную ошибку.

    description анализируется только для выбора формулировки и в результат
    не попадает.
    """
    desc = (description or "").lower()

    if http_status in (401, 404):
        return TelegramApiError(
            "invalid_token",
            "Telegram не принял токен. Проверьте, что токен скопирован "
            "полностью и бот не был отозван в @BotFather.",
        )

    if http_status == 429:
        return TelegramApiError(
            "rate_limited",
            "Telegram временно ограничил запросы. Подождите минуту и повторите.",
        )

    if method == "setWebhook":
        if "https" in desc:
            return TelegramApiError(
                "webhook_https_required",
                "Telegram принимает webhook только по HTTPS. Укажите публичный "
                "HTTPS-адрес приложения (BASE_URL).",
            )
        if "resolve host" in desc or "name or service not known" in desc:
            return TelegramApiError(
                "webhook_host_unreachable",
                "Telegram не смог найти адрес приложения. Проверьте, что домен "
                "доступен из интернета.",
            )
        if "certificate" in desc or "ssl" in desc:
            return TelegramApiError(
                "webhook_certificate_invalid",
                "У адреса приложения недействительный SSL-сертификат — "
                "Telegram отклонил webhook.",
            )
        if "port" in desc:
            return TelegramApiError(
                "webhook_port_unsupported",
                "Telegram принимает webhook только на портах 443, 80, 88, 8443.",
            )
        return TelegramApiError(
            "webhook_rejected",
            f"Telegram отклонил webhook (код {http_status}). Проверьте публичный "
            "адрес приложения.",
        )

    if http_status == 409:
        return TelegramApiError(
            "conflict",
            "Конфликт: с этим ботом уже работает другой процесс (например, "
            "getUpdates). Остановите его и повторите.",
        )

    if http_status >= 500:
        return TelegramApiError(
            "telegram_unavailable",
            "Telegram временно недоступен. Повторите попытку позже.",
        )

    return TelegramApiError(
        "telegram_error", f"Telegram вернул ошибку (код {http_status})."
    )


class TelegramClient:
    def __init__(self, bot_token: str) -> None:
        self._base_url = f"{TELEGRAM_API_BASE}/bot{bot_token}"

    def __repr__(self) -> str:  # токен не должен попасть в repr/логи
        return "TelegramClient(bot_token=***)"

    @property
    def _client(self) -> httpx.AsyncClient:
        """Общий HTTP-клиент из пула."""
        return http_clients.telegram_client

    async def _call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        """Вызывает метод Bot API и возвращает поле ``result``.

        Любой сбой превращается в ``TelegramApiError`` с безопасным текстом.
        """
        url = f"{self._base_url}/{method}"
        try:
            async with timed(f"telegram_{method}"):
                response = await self._client.post(url, json=payload or {})
        except httpx.TimeoutException:
            logger.warning("telegram_api_timeout", method=method)
            raise TelegramApiError(
                "network_timeout",
                "Telegram не ответил вовремя. Повторите попытку.",
            ) from None
        except httpx.HTTPError as exc:
            # str(exc) может содержать URL с токеном — логируем только тип.
            logger.warning(
                "telegram_api_network_error",
                method=method,
                error_type=type(exc).__name__,
            )
            raise TelegramApiError(
                "network_error",
                "Не удалось связаться с Telegram. Проверьте доступ сервера "
                "к api.telegram.org.",
            ) from None

        try:
            body = response.json()
        except ValueError:
            body = None

        if response.status_code == 200 and isinstance(body, dict) and body.get("ok"):
            return body.get("result")

        description = ""
        if isinstance(body, dict):
            description = str(body.get("description") or "")
        logger.warning(
            "telegram_api_error",
            method=method,
            status_code=response.status_code,
        )
        raise _map_error(method, response.status_code, description)

    async def get_me(self) -> TelegramBotInfo:
        """Проверяет токен и возвращает данные бота (метод ``getMe``)."""
        result = await self._call("getMe")
        if not isinstance(result, dict) or not isinstance(result.get("id"), int):
            raise TelegramApiError(
                "telegram_error",
                "Telegram вернул неожиданный ответ на проверку токена.",
            )
        if not result.get("is_bot", True):
            raise TelegramApiError(
                "not_a_bot",
                "Этот токен принадлежит не боту. Создайте бота в @BotFather.",
            )
        return TelegramBotInfo(
            bot_id=result["id"],
            username=result.get("username"),
            first_name=str(result.get("first_name") or ""),
        )

    async def set_webhook_checked(self, url: str, secret_token: str) -> None:
        """Устанавливает webhook; при ошибке бросает ``TelegramApiError``."""
        await self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message"],
            },
        )

    async def delete_webhook(self) -> None:
        """Снимает webhook; при ошибке бросает ``TelegramApiError``."""
        await self._call("deleteWebhook", {"drop_pending_updates": False})

    async def send_message(self, chat_id: int, text: str) -> bool:
        """Отправить сообщение в Telegram чат."""
        payload: dict = {"chat_id": chat_id, "text": text}
        try:
            await self._call("sendMessage", payload)
            return True
        except TelegramApiError as exc:
            logger.error("telegram_send_message_error", chat_id=chat_id, code=exc.code)
            return False

    async def set_webhook(self, url: str, secret_token: str | None = None) -> bool:
        """Установить webhook для бота (bool-вариант для старых вызовов)."""
        payload: dict = {"url": url}
        if secret_token:
            payload["secret_token"] = secret_token
        try:
            await self._call("setWebhook", payload)
            return True
        except TelegramApiError as exc:
            logger.error("telegram_set_webhook_error", code=exc.code)
            return False

    async def close(self) -> None:
        """Клиент общий, закрывается в lifespan."""
        pass
