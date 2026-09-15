import asyncio
from unittest.mock import patch

import httpx
import pytest

from app.core.http_client import HttpClientManager


class TestHttpClientLifecycle:
    def test_start_creates_clients(self):
        mgr = HttpClientManager()
        mgr.start()

        assert isinstance(mgr.llm_client, httpx.AsyncClient)
        assert isinstance(mgr.embedding_client, httpx.AsyncClient)
        assert isinstance(mgr.telegram_client, httpx.AsyncClient)

    @pytest.mark.asyncio
    async def test_close_cleans_up(self):
        mgr = HttpClientManager()
        mgr.start()
        await mgr.close()

        assert mgr._llm_client is None
        assert mgr._embedding_client is None
        assert mgr._telegram_client is None
        assert mgr._started is False

    def test_lazy_init_when_not_started(self):
        mgr = HttpClientManager()

        with patch("app.core.http_client.logger") as mock_logger:
            client = mgr.llm_client

        assert isinstance(client, httpx.AsyncClient)
        assert mgr._started is True
        mock_logger.warning.assert_called_once()

    def test_start_is_idempotent(self):
        mgr = HttpClientManager()
        mgr.start()
        first_client = mgr.llm_client
        mgr.start()
        assert mgr.llm_client is first_client

    def test_separate_timeouts_for_llm_and_embedding(self):
        mgr = HttpClientManager()
        mgr.start()

        llm_timeout = mgr.llm_client.timeout
        emb_timeout = mgr.embedding_client.timeout

        from app.core.config import settings

        assert llm_timeout.read == settings.LLM_TIMEOUT_READ
        assert emb_timeout.read == settings.EMBEDDING_TIMEOUT_READ

    def test_same_client_instance_across_requests(self):
        mgr = HttpClientManager()
        mgr.start()

        first = mgr.llm_client
        second = mgr.llm_client
        assert first is second

    @pytest.mark.asyncio
    async def test_budget_exhausted_stops_execution(self):
        from app.core.request_context import TimeBudget
        from app.core.retry import call_with_retry
        from app.core.provider_errors import ProviderBudgetExhaustedError

        budget = TimeBudget(0.01)
        await asyncio.sleep(0.02)

        async def _func(timeout):
            return "ok"

        with pytest.raises(ProviderBudgetExhaustedError):
            await call_with_retry(
                provider="test",
                func=_func,
                max_retries=3,
                backoff_base=0.01,
                budget=budget,
                timeout=httpx.Timeout(5.0),
            )
