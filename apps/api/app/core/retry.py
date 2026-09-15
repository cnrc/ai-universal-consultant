"""retry-логика для внешних провайдеров."""

import asyncio
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, TypeVar, Awaitable

import httpx

from app.core.config import settings
from app.core.provider_errors import (
    ProviderBudgetExhaustedError,
    ProviderClientError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderServerError,
    ProviderTimeoutError,
)
from app.core.request_context import TimeBudget

logger = logging.getLogger(__name__)


def _parse_retry_after(raw: str | None) -> float:
    """Разобрать заголовок Retry-After."""
    if not raw:
        return 2.0

    try:
        return float(raw)
    except (ValueError, OverflowError):
        pass

    try:
        dt = parsedate_to_datetime(raw)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, delta)
    except (ValueError, TypeError, OverflowError):
        pass

    return 2.0


def classify_error(
    exc: Exception,
    response: httpx.Response | None,
    provider: str,
) -> tuple[bool, float]:
    """Определить: можно ли повторить и сколько ждать."""
    if response is not None:
        code = response.status_code

        if code == 429:
            raw = response.headers.get("Retry-After")
            delay = _parse_retry_after(raw)
            return True, min(delay, 10.0)

        if code == 408:
            return True, 1.0

        if 500 <= code < 600:
            return True, 0.0

        return False, 0.0

    if isinstance(exc, (httpx.ConnectTimeout, httpx.ConnectError)):
        return True, 1.0

    if isinstance(exc, httpx.ReadTimeout):
        return True, 0.0

    if isinstance(exc, (httpx.RequestError, asyncio.TimeoutError)):
        return True, 0.5

    return False, 0.0


def _sanitize_url(url: str) -> str:
    """Убирает query-параметры из URL."""
    return url.split("?")[0]


T = TypeVar("T")


async def call_with_retry(
    *,
    provider: str,
    func: Callable[[httpx.Timeout], Awaitable[T]],
    max_retries: int,
    backoff_base: float,
    budget: TimeBudget | None = None,
    timeout: httpx.Timeout,
) -> T:
    """Вызывает func(effective_timeout) с retry по типу ошибки и учётом бюджета."""
    last_exc: Exception | None = None
    min_budget = settings.MIN_RETRY_BUDGET_SECONDS

    for attempt in range(max_retries + 1):
        if budget is not None:
            if budget.remaining() < min_budget:
                raise ProviderBudgetExhaustedError(
                    provider=provider, elapsed=budget.elapsed
                )

        effective_timeout = (
            budget.clamp_timeout(timeout) if budget is not None else timeout
        )

        try:
            return await func(effective_timeout)

        except httpx.HTTPStatusError as exc:
            last_exc = exc
            is_retryable, suggested_delay = classify_error(exc, exc.response, provider)

            logger.warning(
                "provider_http_error",
                extra={
                    "provider": provider,
                    "attempt": attempt + 1,
                    "max_attempts": max_retries + 1,
                    "status_code": exc.response.status_code,
                    "url": _sanitize_url(str(exc.request.url)),
                    "is_retryable": is_retryable,
                },
            )

            if not is_retryable:
                raise ProviderClientError(
                    provider=provider,
                    status_code=exc.response.status_code,
                ) from exc

            if attempt < max_retries:
                delay = suggested_delay or (backoff_base * (2**attempt))
                if budget is not None and not budget.has_time_for(delay):
                    raise ProviderBudgetExhaustedError(
                        provider=provider, elapsed=budget.elapsed
                    ) from exc
                await asyncio.sleep(delay)
                continue

            code = exc.response.status_code
            if code == 429:
                raise ProviderRateLimitError(provider=provider) from exc
            if code == 408:
                raise ProviderTimeoutError(
                    provider=provider, timeout=timeout.read or 0
                ) from exc
            raise ProviderServerError(provider=provider, status_code=code) from exc

        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            last_exc = exc
            is_retryable, suggested_delay = classify_error(exc, None, provider)

            logger.warning(
                "provider_timeout",
                extra={
                    "provider": provider,
                    "attempt": attempt + 1,
                    "max_attempts": max_retries + 1,
                    "error_type": type(exc).__name__,
                },
            )

            if attempt < max_retries and is_retryable:
                delay = suggested_delay or (backoff_base * (2**attempt))
                if budget is not None and not budget.has_time_for(delay):
                    raise ProviderBudgetExhaustedError(
                        provider=provider, elapsed=budget.elapsed
                    ) from exc
                await asyncio.sleep(delay)
                continue

            raise ProviderTimeoutError(
                provider=provider, timeout=timeout.read or 0
            ) from exc

        except httpx.RequestError as exc:
            last_exc = exc
            is_retryable, suggested_delay = classify_error(exc, None, provider)

            logger.warning(
                "provider_network_error",
                extra={
                    "provider": provider,
                    "attempt": attempt + 1,
                    "max_attempts": max_retries + 1,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )

            if attempt < max_retries and is_retryable:
                delay = suggested_delay or (backoff_base * (2**attempt))
                if budget is not None and not budget.has_time_for(delay):
                    raise ProviderBudgetExhaustedError(
                        provider=provider, elapsed=budget.elapsed
                    ) from exc
                await asyncio.sleep(delay)
                continue

            raise ProviderNetworkError(
                provider=provider,
                error_type=type(exc).__name__,
                detail=str(exc),
            ) from exc

    raise last_exc or RuntimeError(f"{provider}: unexpected retry exit")
