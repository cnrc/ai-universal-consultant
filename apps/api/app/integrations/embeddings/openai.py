import asyncio
import logging
from typing import cast

import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"

MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0
BACKOFF_MULTIPLIER = 2.0


def _build_url() -> str:
    base = (settings.EMBEDDING_API_URL or OPENAI_BASE_URL).rstrip("/")
    return base + "/embeddings"


def _is_retryable(status_code: int | None) -> bool:
    if status_code is None:
        return True
    return status_code in (408, 429, 500, 502, 503, 504)


async def embed_text(text: str) -> list[float]:
    api_key = settings.EMBEDDING_API_KEY
    if not api_key:
        raise ValueError(
            "EMBEDDING_API_KEY не задан. "
            "Укажите его в .env или переменных окружения."
        )

    model = settings.EMBEDDING_MODEL
    url = _build_url()

    last_exc: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": model, "input": text},
                )

                if resp.is_success:
                    data = resp.json()
                    return cast(list[float], data["data"][0]["embedding"])

                if not _is_retryable(resp.status_code):
                    resp.raise_for_status()

                last_exc = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp
                )
        except (httpx.RequestError, asyncio.TimeoutError) as exc:
            last_exc = exc

        if attempt < MAX_RETRIES:
            delay = INITIAL_BACKOFF * (BACKOFF_MULTIPLIER ** (attempt - 1))
            logger.warning(
                "Embedding API error (attempt %d/%d): %s. Retrying in %.1fs...",
                attempt,
                MAX_RETRIES,
                last_exc,
                delay,
            )
            await asyncio.sleep(delay)

    raise last_exc or RuntimeError("Embedding request failed after all retries")
