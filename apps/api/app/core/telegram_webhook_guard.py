"""ASGI-защита публичного Telegram webhook.

Ограничивает размер тела и частоту запросов ДО парсинга JSON/Pydantic и до
обращения к БД. Nginx дополнительно ограничивает тело и частоту по IP.
"""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from app.core.config import settings
from app.core.rate_limit import SlidingWindowRateLimiter, webhook_rate_limiter

ASGIApp = Callable[
    [dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]],
    Awaitable[None],
]


def _header_value(scope: dict[str, Any], name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if isinstance(key, (bytes, bytearray)) and bytes(key).lower() == name:
            if not isinstance(value, (bytes, bytearray)):
                return None
            try:
                return bytes(value).decode("latin-1")
            except UnicodeDecodeError:
                return None
    return None


def _client_ip(scope: dict[str, Any]) -> str:
    # nginx перезаписывает X-Real-IP значением remote_addr.
    real_ip = _header_value(scope, b"x-real-ip")
    if real_ip:
        return real_ip.strip()
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client:
        return str(client[0])
    return "unknown"


async def _send_json(send, status_code: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class TelegramWebhookGuardMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        body_limit: int | None = None,
        ip_limit: int | None = None,
        limiter: SlidingWindowRateLimiter | None = None,
    ) -> None:
        self.app = app
        self.body_limit = (
            body_limit
            if body_limit is not None
            else settings.TELEGRAM_WEBHOOK_BODY_MAX_BYTES
        )
        self.ip_limit = (
            ip_limit
            if ip_limit is not None
            else settings.TELEGRAM_WEBHOOK_IP_RATE_LIMIT_PER_MINUTE
        )
        self.limiter = limiter or webhook_rate_limiter
        prefix = settings.API_V1_PREFIX.rstrip("/")
        self.webhook_prefix = f"{prefix}/telegram/webhook/"

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(
            self.webhook_prefix
        ):
            await self.app(scope, receive, send)
            return

        ip = _client_ip(scope)
        if not self.limiter.allow(
            f"tg-webhook-ip:{ip}", limit=self.ip_limit, window_seconds=60.0
        ):
            await _send_json(send, 429, {"detail": "Too many requests"})
            return

        content_length = _header_value(scope, b"content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.body_limit:
                    await _send_json(send, 413, {"detail": "Request body too large"})
                    return
            except ValueError:
                await _send_json(send, 400, {"detail": "Invalid Content-Length"})
                return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            if message.get("type") != "http.request":
                continue
            chunk = message.get("body") or b""
            total += len(chunk)
            if total > self.body_limit:
                await _send_json(send, 413, {"detail": "Request body too large"})
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        full_body = b"".join(chunks)
        body_sent = False

        async def replay_receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {
                    "type": "http.request",
                    "body": full_body,
                    "more_body": False,
                }
            return await receive()

        await self.app(scope, replay_receive, send)
