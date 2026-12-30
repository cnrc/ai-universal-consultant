"""Юнит-тесты security-хардненинга Telegram webhook."""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.routers.telegram import _matches
from app.core.config import settings
from app.core.encrypted_column import decrypt_text_at_rest, encrypt_text_at_rest
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.telegram_webhook_guard import TelegramWebhookGuardMiddleware
from app.schemas.telegram import (
    TelegramChat,
    TelegramMessage,
    TelegramUpdate,
    TelegramUser,
)

pytestmark = pytest.mark.unit


def test_matches_rejects_non_ascii_header_without_type_error():
    assert _matches("secret", "secret") is True
    assert _matches("secret", "wrong") is False
    # latin-1 «ÿþ»: раньше compare_digest(str, str) бросал TypeError.
    assert _matches("secret", "ÿþ") is False
    assert _matches(None, "secret") is False
    assert _matches("", "") is False


def test_telegram_update_schema_limits_and_bounds():
    valid = TelegramUpdate(
        update_id=1,
        message=TelegramMessage(
            message_id=1,
            **{"from": TelegramUser(id=1, first_name="User")},
            chat=TelegramChat(id=1, type="private"),
            date=0,
            text="ok",
        ),
    )
    assert valid.update_id == 1

    with pytest.raises(ValidationError):
        TelegramUpdate(update_id=-1)
    with pytest.raises(ValidationError):
        TelegramUpdate(update_id=2**31)
    with pytest.raises(ValidationError):
        TelegramUpdate(
            update_id=1,
            message=TelegramMessage(
                message_id=1,
                **{"from": TelegramUser(id=1, first_name="User")},
                chat=TelegramChat(id=1, type="private"),
                date=0,
                text="x" * 4097,
            ),
        )


def test_sliding_window_rate_limiter():
    limiter = SlidingWindowRateLimiter()
    assert limiter.allow("k", limit=2, window_seconds=60, now=100.0) is True
    assert limiter.allow("k", limit=2, window_seconds=60, now=101.0) is True
    assert limiter.allow("k", limit=2, window_seconds=60, now=102.0) is False
    assert limiter.allow("k", limit=2, window_seconds=60, now=161.1) is True
    limiter.reset()
    assert limiter.allow("k", limit=2, window_seconds=60, now=162.0) is True


def test_webhook_guard_middleware_limits_body_and_rate():
    app = FastAPI()

    @app.post(f"{settings.API_V1_PREFIX}/telegram/webhook/{{bot_id}}")
    async def webhook(bot_id: str):
        return {"status": "ok"}

    limiter = SlidingWindowRateLimiter()
    app.add_middleware(
        TelegramWebhookGuardMiddleware,
        body_limit=32,
        ip_limit=3,
        limiter=limiter,
    )
    client = TestClient(app)
    path = f"{settings.API_V1_PREFIX}/telegram/webhook/00000000-0000-0000-0000-000000000000"

    too_large = client.post(path, content=b"x" * 33)
    assert too_large.status_code == 413
    first = client.post(path, json={"ok": True})
    second = client.post(path, json={"ok": True})
    third = client.post(path, json={"ok": True})
    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429


def test_celery_worker_logging_sets_httpx_warning():
    from app.tasks import celery_app as celery_module

    logging.getLogger("httpx").setLevel(logging.INFO)
    logging.getLogger("httpcore").setLevel(logging.INFO)
    celery_module._configure_worker_logging()
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


@pytest.mark.asyncio
async def test_telegram_client_send_message_passes_reply_markup(monkeypatch):
    from app.integrations.telegram.client import TelegramClient

    client = TelegramClient("123456789:AAH_unit_test_token_0123456789abcdef")
    captured: dict = {}

    async def fake_call(method, payload=None):
        captured["method"] = method
        captured["payload"] = payload
        return {"message_id": 1}

    monkeypatch.setattr(client, "_call", fake_call)
    markup = {"inline_keyboard": [[{"text": "Ответить", "callback_data": "esc:x"}]]}
    assert await client.send_message(42, "hi", reply_markup=markup) is True
    assert captured["method"] == "sendMessage"
    assert captured["payload"] == {
        "chat_id": 42,
        "text": "hi",
        "reply_markup": markup,
    }


def test_encrypted_string_helpers_do_not_store_plaintext():
    encrypted = encrypt_text_at_rest("webhook-secret")
    assert encrypted != "webhook-secret"
    assert encrypted.startswith("enc:")
    assert decrypt_text_at_rest(encrypted) == "webhook-secret"
    # Legacy plaintext читается без падения до backfill.
    assert decrypt_text_at_rest("legacy-secret") == "legacy-secret"
