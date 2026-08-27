from unittest.mock import AsyncMock, MagicMock
import asyncio
import httpx
import pytest

from app.core.retry import call_with_retry, classify_error
from app.core.request_context import TimeBudget
from app.core.provider_errors import (
    ProviderClientError,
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

        async def _func():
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

        async def _func():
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
        async def _func():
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
        async def _func():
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

        async def _func():
            raise httpx.HTTPStatusError("429", request=request, response=resp)

        with pytest.raises(ProviderRateLimitError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=1,
                backoff_base=0.01,
                timeout=httpx.Timeout(5.0),
            )
