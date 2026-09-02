"""LLM-адаптер для Timeweb."""

import httpx

from app.core.config import settings
from app.core.http_client import http_clients
from app.core.logging import get_logger
from app.core.request_context import TimeBudget
from app.core.retry import call_with_retry
from app.core.timing import timed
from app.integrations.llm import LLMProvider, LLMConfig, LLMMessage

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://api.timeweb.ai/v1"


class TimewebLLMProvider(LLMProvider):
    def __init__(self, config: LLMConfig) -> None:
        super().__init__(config)
        self._base_url = (config.base_url or DEFAULT_BASE_URL).rstrip("/")

    async def generate(
        self,
        messages: list[LLMMessage],
        budget: TimeBudget | None = None,
    ) -> str:
        url = f"{self._base_url}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        client = http_clients.llm_client
        timeout = httpx.Timeout(
            connect=settings.LLM_TIMEOUT_CONNECT,
            read=settings.LLM_TIMEOUT_READ,
            write=settings.LLM_TIMEOUT_WRITE,
            pool=settings.LLM_TIMEOUT_POOL,
        )

        async def _single_call(effective_timeout: httpx.Timeout) -> str:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.config.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=effective_timeout,
            )
            if resp.is_success:
                data = resp.json()
                return str(data["choices"][0]["message"]["content"])
            resp.raise_for_status()
            return ""

        async with timed("llm_generate", provider="timeweb", model=self.config.model):
            return await call_with_retry(
                provider="timeweb",
                func=_single_call,
                max_retries=settings.LLM_MAX_RETRIES,
                backoff_base=settings.LLM_RETRY_BACKOFF_BASE,
                budget=budget,
                timeout=timeout,
            )


__all__ = ["TimewebLLMProvider"]
