"""Клиент Telegram Bot API.

Безопасность токена:
- Bot Token входит в URL запроса (``/bot<TOKEN>/method``) — так устроен Telegram
  Bot API. Поэтому ни URL, ни тексты исключений httpx (в них URL попадает целиком)
  нельзя ни логировать, ни возвращать наружу. Методы не используют
  ``raise_for_status`` и превращают любую ошибку в ``TelegramApiError`` с заранее
  заготовленным безопасным текстом, а исходное исключение отбрасывается
  (``from None``).
- Сырой ``description`` из ответа Telegram наружу тоже не отдаётся: пользователь
  видит только фиксированные формулировки по коду ошибки.
- ``TelegramApiError.temporary`` отделяет временные сбои (сеть, таймаут, 429,
  5xx) от постоянных (невалидный токен, отклонённый webhook и т.п.).
"""

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.http_client import http_clients
from app.core.logging import get_logger
from app.core.timing import timed

logger = get_logger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"

_TEMPORARY_CODES = frozenset(
    {"network_timeout", "network_error", "telegram_unavailable", "rate_limited"}
)


class TelegramApiError(Exception):
    """Ошибка обращения к Telegram Bot API с безопасным для UI текстом.

    ``code`` — стабильный машинный код (для UI и тестов), ``user_message`` —
    человекочитаемое описание без токена, URL и сырого ответа Telegram.
    ``temporary`` — можно ли безопасно повторить операцию позже.
    """

    def __init__(self, code: str, user_message: str) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message
        self.temporary = code in _TEMPORARY_CODES


@dataclass(frozen=True)
class TelegramBotInfo:
    """Результат ``getMe``: публичные данные бота."""

    bot_id: int
    username: str | None
    first_name: str


@dataclass(frozen=True)
class TelegramWebhookInfo:
    """Безопасное подмножество результата ``getWebhookInfo``."""

    url: str
    pending_update_count: int = 0


def _unexpected_response() -> TelegramApiError:
    return TelegramApiError(
        "telegram_unexpected_response",
        "Telegram вернул неожиданный ответ. Повторите попытку позже.",
    )


def _map_error(
    method: str, http_status: int, description: str, error_code: int | None = None
) -> TelegramApiError:
    """Переводит ответ Telegram в безопасную ошибку.

    Порядок проверок важен: временные ошибки (429/5xx), невалидный токен и
    конфликт должны классифицироваться раньше специфичных ошибок setWebhook,
    иначе, например, 5xx с текстом про HTTPS был бы ошибочно показан как
    проблема публичного URL. ``description`` используется только для выбора
    формулировки и в результат не попадает.
    """
    status = (
        error_code if isinstance(error_code, int) and error_code > 0 else http_status
    )
    desc = (description or "").lower()

    if status == 429:
        return TelegramApiError(
            "rate_limited",
            "Telegram временно ограничил запросы. Подождите минуту и повторите.",
        )
    if status >= 500:
        return TelegramApiError(
            "telegram_unavailable",
            "Telegram временно недоступен. Повторите попытку позже.",
        )
    if status in (401, 403, 404):
        return TelegramApiError(
            "invalid_token",
            "Telegram не принял токен. Проверьте, что токен скопирован "
            "полностью и бот не был отозван в @BotFather.",
        )
    if status == 409:
        return TelegramApiError(
            "conflict",
            "Конфликт: с этим ботом уже работает другой процесс (например, "
            "getUpdates). Остановите его и повторите.",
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
            f"Telegram отклонил webhook (код {status}). Проверьте публичный "
            "адрес приложения.",
        )

    return TelegramApiError("telegram_error", f"Telegram вернул ошибку (код {status}).")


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

        if isinstance(body, dict) and body.get("ok") is True:
            if response.status_code == 200:
                return body.get("result")
            logger.warning(
                "telegram_api_inconsistent_response",
                method=method,
                status_code=response.status_code,
            )
            raise _unexpected_response()

        description = ""
        body_error_code: int | None = None
        if isinstance(body, dict):
            description = str(body.get("description") or "")
            raw_code = body.get("error_code")
            if isinstance(raw_code, int) and not isinstance(raw_code, bool):
                body_error_code = raw_code
        if response.status_code == 200:
            logger.warning(
                "telegram_api_unexpected_response",
                method=method,
                status_code=response.status_code,
                body_is_dict=isinstance(body, dict),
            )
            raise _unexpected_response()

        logger.warning(
            "telegram_api_error",
            method=method,
            status_code=response.status_code,
        )
        raise _map_error(
            method, response.status_code, description, error_code=body_error_code
        )

    async def get_me(self) -> TelegramBotInfo:
        """Проверяет токен и возвращает данные бота (метод ``getMe``)."""
        result = await self._call("getMe")
        if not isinstance(result, dict):
            raise _unexpected_response()
        bot_id = result.get("id")
        if not isinstance(bot_id, int) or isinstance(bot_id, bool) or bot_id <= 0:
            raise _unexpected_response()
        is_bot = result.get("is_bot")
        if not isinstance(is_bot, bool):
            # Отсутствие/нестроковый is_bot — некорректный ответ, а не «бот».
            raise _unexpected_response()
        if is_bot is not True:
            raise TelegramApiError(
                "not_a_bot",
                "Этот токен принадлежит не боту. Создайте бота в @BotFather.",
            )
        username = result.get("username")
        if username is not None and not isinstance(username, str):
            raise _unexpected_response()
        first_name = result.get("first_name")
        if first_name is not None and not isinstance(first_name, str):
            raise _unexpected_response()
        return TelegramBotInfo(
            bot_id=bot_id,
            username=username,
            first_name=first_name or "",
        )

    async def get_webhook_info(self) -> TelegramWebhookInfo:
        """Возвращает фактическое состояние webhook из Telegram."""
        result = await self._call("getWebhookInfo")
        if not isinstance(result, dict):
            raise _unexpected_response()
        url = result.get("url")
        if not isinstance(url, str):
            raise _unexpected_response()
        pending = result.get("pending_update_count", 0)
        if not isinstance(pending, int) or isinstance(pending, bool) or pending < 0:
            pending = 0
        return TelegramWebhookInfo(url=url, pending_update_count=pending)

    async def set_webhook_checked(self, url: str, secret_token: str) -> None:
        """Устанавливает webhook; при ошибке/неожиданном ответе бросает ошибку."""
        result = await self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message"],
            },
        )
        if result is not True:
            logger.warning("telegram_set_webhook_unexpected_result")
            raise _unexpected_response()

    async def delete_webhook(self) -> None:
        """Снимает webhook; при ошибке/неожиданном ответе бросает ошибку."""
        result = await self._call("deleteWebhook", {"drop_pending_updates": False})
        if result is not True:
            logger.warning("telegram_delete_webhook_unexpected_result")
            raise _unexpected_response()

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        """Отправить сообщение в Telegram чат (опционально inline-клавиатура)."""
        payload: dict = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        try:
            result = await self._call("sendMessage", payload)
            return isinstance(result, dict)
        except TelegramApiError as exc:
            logger.error("telegram_send_message_error", chat_id=chat_id, code=exc.code)
            return False

    async def answer_callback_query(
        self, callback_query_id: str, text: str | None = None
    ) -> bool:
        """Подтвердить нажатие inline-кнопки (убрать индикатор загрузки)."""
        payload: dict = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        try:
            await self._call("answerCallbackQuery", payload)
            return True
        except TelegramApiError as exc:
            logger.warning("telegram_answer_callback_error", code=exc.code)
            return False

    async def set_webhook(self, url: str, secret_token: str | None = None) -> bool:
        """Установить webhook для бота (bool-вариант)."""
        payload: dict = {"url": url}
        if secret_token:
            payload["secret_token"] = secret_token
        try:
            result = await self._call("setWebhook", payload)
            return result is True
        except TelegramApiError as exc:
            logger.error("telegram_set_webhook_error", code=exc.code)
            return False

    async def close(self) -> None:
        """Клиент общий, закрывается в lifespan."""
        pass
