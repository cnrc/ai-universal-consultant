from __future__ import annotations

import httpx
from structlog import get_logger

from app.core.config import settings
from app.core.http_client import http_clients
from app.core.request_context import TimeBudget
from app.core.retry import call_with_retry
from app.core.timing import timed

logger = get_logger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"


def _build_url() -> str:
    base = (settings.EMBEDDING_API_URL or OPENAI_BASE_URL).rstrip("/")
    return base + "/embeddings"


def _build_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = settings.EMBEDDING_API_KEY
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


async def _single_batch_call(payload: dict, timeout: httpx.Timeout) -> dict:
    client = http_clients.embedding_client
    response = await client.post(
        _build_url(),
        headers=_build_headers(),
        json=payload,
        timeout=timeout,
    )
    response.raise_for_status()
    data: dict = response.json()
    return data


async def embed_batch(
    texts: list[str],
    *,
    budget: TimeBudget | None = None,
    timeout: httpx.Timeout | None = None,
    model: str | None = None,
) -> list[list[float]]:
    """Получить эмбеддинги для батча текстов через OpenAI-compatible API."""
    if not texts:
        return []

    model_name = model or settings.EMBEDDING_MODEL
    payload: dict = {"model": model_name, "input": texts}

    effective_timeout = timeout or httpx.Timeout(
        connect=settings.EMBEDDING_TIMEOUT_CONNECT,
        read=settings.EMBEDDING_TIMEOUT_READ,
        write=settings.EMBEDDING_TIMEOUT_WRITE,
        pool=settings.EMBEDDING_TIMEOUT_POOL,
    )

    async with timed(
        "embed_batch", provider="openai", model=model_name, batch_size=len(texts)
    ):

        async def _call(timeout: httpx.Timeout) -> dict:
            return await _single_batch_call(payload, timeout)

        data = await call_with_retry(
            provider="embedding/openai",
            func=_call,
            max_retries=settings.EMBEDDING_MAX_RETRIES,
            backoff_base=settings.EMBEDDING_RETRY_BACKOFF_BASE,
            budget=budget,
            timeout=effective_timeout,
        )

    embeddings: list[list[float]] = []
    items = data.get("data", [])
    if len(items) == len(texts):
        for item in items:
            embeddings.append(list(item.get("embedding", [])))
    else:
        for i in range(len(texts)):
            if i < len(items):
                embeddings.append(list(items[i].get("embedding", [])))
            else:
                embeddings.append([])

    return embeddings


async def embed_text(
    text: str,
    *,
    budget: TimeBudget | None = None,
    timeout: httpx.Timeout | None = None,
    model: str | None = None,
) -> list[float]:
    """Получить embedding для одного текста."""
    result = await embed_batch([text], budget=budget, timeout=timeout, model=model)
    if not result:
        return []
    return result[0]
