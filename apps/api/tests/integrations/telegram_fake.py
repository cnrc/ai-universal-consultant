"""Stateful fake Telegram Bot API для интеграционных тестов.

Хранит фактическое состояние webhook'ов по реальному bot_id (как Telegram:
один webhook на бота), умеет отдавать getWebhookInfo, инвалидировать токены,
эмулировать временные/постоянные ошибки и блокировки (asyncio.Event) для
проверки сериализации и порядка вызовов.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from app.core.config import settings
from app.integrations.telegram.client import (
    TelegramApiError,
    TelegramBotInfo,
    TelegramWebhookInfo,
)

TOKEN_A = "111111111:AAH_tokenA_0123456789abcdefghijklmnop"
TOKEN_A2 = "111111111:AAH_tokenA2_reissued_0123456789abcdefghij"
TOKEN_B = "222222222:AAH_tokenB_0123456789abcdefghijklmnop"
TOKEN_C = "333333333:AAH_tokenC_0123456789abcdefghijklmnop"

BOT_A = TelegramBotInfo(111111111, "bot_a", "Bot A")
BOT_B = TelegramBotInfo(222222222, "bot_b", "Bot B")
BOT_C = TelegramBotInfo(333333333, "bot_c", "Bot C")

BOTS: dict[str, TelegramBotInfo] = {
    TOKEN_A: BOT_A,
    TOKEN_A2: BOT_A,
    TOKEN_B: BOT_B,
    TOKEN_C: BOT_C,
}


class FakeTelegram:
    """Заменяет TelegramClient; состояние webhook'ов общее для всех клиентов."""

    calls: list[tuple[str, str]] = []
    # bot_id -> {"url": str, "secret": str, "token": str}
    webhooks: dict[int, dict[str, str]] = {}
    last_webhook: Optional[tuple[str, str]] = None

    webhook_error: Optional[TelegramApiError] = None
    set_webhook_errors: dict[str, TelegramApiError] = {}
    # Ошибка после фактического применения setWebhook (потерянный ответ).
    set_webhook_apply_then_errors: dict[str, TelegramApiError] = {}
    delete_errors: dict[str, TelegramApiError] = {}
    get_me_errors: dict[str, TelegramApiError] = {}
    get_webhook_errors: dict[str, TelegramApiError] = {}
    invalid_tokens: set[str] = set()

    # Блокировки/хуки для конкурентных сценариев (создаются в event loop теста)
    set_webhook_gates: dict[str, asyncio.Event] = {}
    delete_webhook_gates: dict[str, asyncio.Event] = {}
    on_set_webhook: Optional[Callable[..., Any]] = None
    on_delete_webhook: Optional[Callable[..., Any]] = None

    def __init__(self, token: str) -> None:
        self._token = token

    def __repr__(self) -> str:
        return "FakeTelegram(token=***)"

    @classmethod
    def reset(cls) -> None:
        cls.calls = []
        cls.webhooks = {}
        cls.last_webhook = None
        cls.webhook_error = None
        cls.set_webhook_errors = {}
        cls.set_webhook_apply_then_errors = {}
        cls.delete_errors = {}
        cls.get_me_errors = {}
        cls.get_webhook_errors = {}
        cls.invalid_tokens = set()
        cls.set_webhook_gates = {}
        cls.delete_webhook_gates = {}
        cls.on_set_webhook = None
        cls.on_delete_webhook = None

    async def get_me(self) -> TelegramBotInfo:
        FakeTelegram.calls.append(("get_me", self._token))
        if self._token in FakeTelegram.invalid_tokens:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        err = FakeTelegram.get_me_errors.get(self._token)
        if err is not None:
            raise err
        if self._token not in BOTS:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        return BOTS[self._token]

    async def set_webhook_checked(self, url: str, secret_token: str) -> None:
        FakeTelegram.calls.append(("set_webhook", self._token))
        gate = FakeTelegram.set_webhook_gates.get(self._token)
        if gate is not None:
            await gate.wait()
        if self._token in FakeTelegram.invalid_tokens:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        info = BOTS.get(self._token)
        if info is None:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        err = (
            FakeTelegram.set_webhook_errors.get(self._token)
            or FakeTelegram.webhook_error
        )
        if err is not None:
            raise err
        FakeTelegram.last_webhook = (url, secret_token)
        FakeTelegram.webhooks[info.bot_id] = {
            "url": url,
            "secret": secret_token,
            "token": self._token,
        }
        callback = FakeTelegram.on_set_webhook
        if callback is not None:
            result = callback(self._token, url, secret_token)
            if asyncio.iscoroutine(result):
                await result
        apply_then_error = FakeTelegram.set_webhook_apply_then_errors.get(self._token)
        if apply_then_error is not None:
            raise apply_then_error

    async def delete_webhook(self) -> None:
        FakeTelegram.calls.append(("delete_webhook", self._token))
        gate = FakeTelegram.delete_webhook_gates.get(self._token)
        if gate is not None:
            await gate.wait()
        if self._token in FakeTelegram.invalid_tokens:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        info = BOTS.get(self._token)
        if info is None:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        err = FakeTelegram.delete_errors.get(self._token)
        if err is not None:
            raise err
        FakeTelegram.webhooks.pop(info.bot_id, None)
        callback = FakeTelegram.on_delete_webhook
        if callback is not None:
            result = callback(self._token)
            if asyncio.iscoroutine(result):
                await result

    async def get_webhook_info(self) -> TelegramWebhookInfo:
        FakeTelegram.calls.append(("get_webhook_info", self._token))
        if self._token in FakeTelegram.invalid_tokens:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        info = BOTS.get(self._token)
        if info is None:
            raise TelegramApiError("invalid_token", "Telegram не принял токен.")
        err = FakeTelegram.get_webhook_errors.get(self._token)
        if err is not None:
            raise err
        webhook = FakeTelegram.webhooks.get(info.bot_id)
        if webhook is None:
            return TelegramWebhookInfo(url="", pending_update_count=0)
        return TelegramWebhookInfo(url=webhook["url"], pending_update_count=0)

    async def close(self) -> None:
        pass


def install_fake_telegram(monkeypatch) -> type[FakeTelegram]:
    FakeTelegram.reset()
    monkeypatch.setattr("app.services.telegram_connection.TelegramClient", FakeTelegram)
    monkeypatch.setattr(
        settings, "TELEGRAM_WEBHOOK_BASE_URL", "https://app.example.com"
    )
    return FakeTelegram


def expected_webhook_url(config_id) -> str:
    return f"https://app.example.com/api/v1/telegram/webhook/{config_id}"
