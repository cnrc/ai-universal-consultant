from unittest.mock import AsyncMock, MagicMock
import asyncio
import httpx
import pytest

from app.core.retry import call_with_retry, classify_error, _parse_retry_after
from app.core.request_context import TimeBudget
from app.core.provider_errors import (
    ProviderClientError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderBudgetExhaustedError,
)


def _mock_response(status_code, headers=None):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    return resp


class TestClassifyError:
    def test_429_is_retryable_with_retry_after(self):
        resp = _mock_response(429, {"Retry-After": "3"})
        retryable, delay = classify_error(Exception(), resp, "test")
        assert retryable is True
        assert delay == 3.0

    def test_500_is_retryable(self):
        retryable, _ = classify_error(Exception(), _mock_response(500), "test")
        assert retryable is True

    def test_401_is_not_retryable(self):
        retryable, _ = classify_error(Exception(), _mock_response(401), "test")
        assert retryable is False

    def test_connect_timeout_is_retryable(self):
        retryable, _ = classify_error(httpx.ConnectTimeout("x"), None, "test")
        assert retryable is True


class TestParseRetryAfter:
    def test_numeric_seconds(self):
        assert _parse_retry_after("3") == 3.0

    def test_float_seconds(self):
        assert _parse_retry_after("1.5") == 1.5

    def test_none_fallback(self):
        assert _parse_retry_after(None) == 2.0

    def test_empty_string_fallback(self):
        assert _parse_retry_after("") == 2.0

    def test_invalid_string_fallback(self):
        assert _parse_retry_after("not-a-number-or-date") == 2.0

    def test_http_date_parsed(self):
        from email.utils import format_datetime
        from datetime import datetime, timezone, timedelta

        future = datetime.now(timezone.utc) + timedelta(seconds=30)
        header = format_datetime(future, usegmt=True)
        result = _parse_retry_after(header)
        assert result >= 25


class TestCallWithRetry:
    @pytest.mark.asyncio
    async def test_success_first_try(self):
        func = AsyncMock(return_value="ok")
        result = await call_with_retry(
            provider="test",
            func=func,
            max_retries=2,
            backoff_base=0.01,
            timeout=httpx.Timeout(5.0),
        )
        assert result == "ok"
        assert func.call_count == 1

    @pytest.mark.asyncio
    async def test_retry_on_500_then_success(self):
        request = MagicMock(spec=httpx.Request)
        request.url = "https://example.com/api"
        resp_500 = MagicMock(spec=httpx.Response)
        resp_500.status_code = 500
        resp_500.headers = {}
        resp_500.request = request

        calls = 0

        async def _func(timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.HTTPStatusError("500", request=request, response=resp_500)
            return "ok"

        result = await call_with_retry(
            provider="test",
            func=_func,
            max_retries=2,
            backoff_base=0.01,
            timeout=httpx.Timeout(5.0),
        )
        assert result == "ok"
        assert calls == 2

    @pytest.mark.asyncio
    async def test_401_no_retry(self):
        request = MagicMock(spec=httpx.Request)
        request.url = "https://example.com/api"
        resp = MagicMock(spec=httpx.Response)
        resp.status_code = 401
        resp.headers = {}
        resp.request = request

        async def _func(timeout):
            raise httpx.HTTPStatusError("401", request=request, response=resp)

        with pytest.raises(ProviderClientError) as info:
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=3,
                backoff_base=0.01,
                timeout=httpx.Timeout(5.0),
            )
        assert info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_timeout_raises_provider_timeout(self):
        async def _func(timeout):
            raise httpx.ReadTimeout("timeout")

        with pytest.raises(ProviderTimeoutError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=1,
                backoff_base=0.01,
                timeout=httpx.Timeout(5.0),
            )

    @pytest.mark.asyncio
    async def test_budget_exhausted(self):
        async def _func(timeout):
            raise httpx.ReadTimeout("timeout")

        budget = TimeBudget(0.01)
        await asyncio.sleep(0.02)

        with pytest.raises(ProviderBudgetExhaustedError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=3,
                backoff_base=0.01,
                budget=budget,
                timeout=httpx.Timeout(5.0),
            )

    @pytest.mark.asyncio
    async def test_429_all_retries_exhausted(self):
        request = MagicMock(spec=httpx.Request)
        request.url = "https://example.com/api"
        resp = MagicMock(spec=httpx.Response)
        resp.status_code = 429
        resp.headers = {"Retry-After": "0.01"}
        resp.request = request

        async def _func(timeout):
            raise httpx.HTTPStatusError("429", request=request, response=resp)

        with pytest.raises(ProviderRateLimitError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=1,
                backoff_base=0.01,
                timeout=httpx.Timeout(5.0),
            )

    @pytest.mark.asyncio
    async def test_network_error_raises_provider_network_error(self):

        async def _func(timeout):
            raise httpx.ConnectError("DNS resolution failed")

        with pytest.raises(ProviderNetworkError) as info:
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=1,
                backoff_base=0.01,
                timeout=httpx.Timeout(5.0),
            )
        assert info.value.error_type == "ConnectError"

    @pytest.mark.asyncio
    async def test_budget_checked_before_first_attempt(self):
        call_count = 0

        async def _func(timeout):
            nonlocal call_count
            call_count += 1
            return "ok"

        budget = TimeBudget(0.01)
        await asyncio.sleep(0.02)

        with pytest.raises(ProviderBudgetExhaustedError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=3,
                backoff_base=0.01,
                budget=budget,
                timeout=httpx.Timeout(5.0),
            )
        assert call_count == 0, "func не должна вызываться при истекшем бюджете"

    @pytest.mark.asyncio
    async def test_effective_timeout_clamped_by_budget(self):
        received_timeouts: list[httpx.Timeout] = []

        async def _func(timeout: httpx.Timeout):
            received_timeouts.append(timeout)
            return "ok"

        budget = TimeBudget(5.0)
        base_timeout = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)

        await call_with_retry(
            provider="test",
            func=_func,
            max_retries=0,
            backoff_base=0.01,
            budget=budget,
            timeout=base_timeout,
        )

        assert len(received_timeouts) == 1
        t = received_timeouts[0]
        assert t.read is not None and t.read <= 5.1
        assert t.connect is not None and t.connect <= 5.1
        assert t.write is not None and t.write <= 5.1
        assert t.pool is not None and t.pool <= 5.1
