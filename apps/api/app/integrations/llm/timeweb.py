import asyncio
import logging

import httpx

from app.integrations.llm import LLMProvider, LLMConfig, LLMMessage

logger = logging.getLogger(__name__)

TIMEWEB_BASE_URL = "https://api.timeweb.cloud/llm/v1"

MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0
BACKOFF_MULTIPLIER = 2.0


def _is_retryable(status_code: int | None) -> bool:
    if status_code is None:
        return True
    return status_code in (408, 429, 500, 502, 503, 504)


class TimewebLLMProvider(LLMProvider):
    def __init__(self, config: LLMConfig) -> None:
        super().__init__(config)
        self._base_url = (config.base_url or TIMEWEB_BASE_URL).rstrip("/")

    async def generate(
        self,
        messages: list[LLMMessage],
    ) -> str:
        url = f"{self._base_url}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }

        last_exc: Exception | None = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                async with httpx.AsyncClient(timeout=60) as client:
                    resp = await client.post(
                        url,
                        headers={
                            "Authorization": f"Bearer {self.config.api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )

                    if resp.is_success:
                        data = resp.json()
                        return str(data["choices"][0]["message"]["content"])

                    if not _is_retryable(resp.status_code):
                        resp.raise_for_status()

                    last_exc = httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
            except (httpx.RequestError, asyncio.TimeoutError) as exc:
                last_exc = exc

            if attempt < MAX_RETRIES:
                delay = INITIAL_BACKOFF * (BACKOFF_MULTIPLIER ** (attempt - 1))
                logger.warning(
                    "Timeweb LLM API error (attempt %d/%d): %s. Retrying in %.1fs...",
                    attempt,
                    MAX_RETRIES,
                    last_exc,
                    delay,
                )
                await asyncio.sleep(delay)

        raise last_exc or RuntimeError("Timeweb LLM request failed after all retries")


__all__ = ["TimewebLLMProvider"]
