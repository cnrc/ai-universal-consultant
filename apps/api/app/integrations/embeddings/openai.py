"""Embedding-адаптер для OpenAI-совместимых API."""

from typing import cast

import httpx

from app.core.config import settings
from app.core.http_client import http_clients
from app.core.logging import get_logger
from app.core.request_context import TimeBudget
from app.core.retry import call_with_retry
from app.core.timing import timed

logger = get_logger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"


def _build_url() -> str:
    base = (settings.EMBEDDING_API_URL or OPENAI_BASE_URL).rstrip("/")
    return base + "/embeddings"


async def embed_text(text: str, budget: TimeBudget | None = None) -> list[float]:
    """Получить embedding через OpenAI-совместимый API."""
    api_key = settings.EMBEDDING_API_KEY
    if not api_key:
        raise ValueError("EMBEDDING_API_KEY не задан.")

    model = settings.EMBEDDING_MODEL
    url = _build_url()
    client = http_clients.embedding_client
    timeout = httpx.Timeout(
        connect=settings.EMBEDDING_TIMEOUT_CONNECT,
        read=settings.EMBEDDING_TIMEOUT_READ,
        write=settings.EMBEDDING_TIMEOUT_WRITE,
        pool=settings.EMBEDDING_TIMEOUT_POOL,
    )

    async def _single_call(effective_timeout: httpx.Timeout) -> list[float]:
        resp = await client.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={"model": model, "input": text},
            timeout=effective_timeout,
        )
        if resp.is_success:
            data = resp.json()
            return cast(list[float], data["data"][0]["embedding"])
        resp.raise_for_status()
        return []

    async with timed("embed_text", provider="openai", model=model):
        return await call_with_retry(
            provider="embedding/openai",
            func=_single_call,
            max_retries=settings.EMBEDDING_MAX_RETRIES,
            backoff_base=0.5,
            budget=budget,
            timeout=timeout,
        )
