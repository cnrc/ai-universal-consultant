from __future__ import annotations

from app.core.config import settings
from app.core.request_context import TimeBudget


async def embed_batch(
    texts: list[str],
    budget: TimeBudget | None = None,
    timeout=None,
) -> list[list[float]]:
    """Получить эмбеддинги для батча текстов через настроенный провайдер."""
    provider = settings.EMBEDDING_PROVIDER
    if provider == "hash":
        from app.integrations.embeddings.hash import embed_batch as _hash_embed_batch

        return await _hash_embed_batch(texts, budget=budget, timeout=timeout)
    if provider == "openai":
        from app.integrations.embeddings.openai import (
            embed_batch as _openai_embed_batch,
        )

        return await _openai_embed_batch(texts, budget=budget, timeout=timeout)
    raise ValueError(f"Unknown embedding provider: {provider}")


async def embed_text(
    text: str, budget: TimeBudget | None = None, timeout=None
) -> list[float]:
    """Получить embedding для текста через настроенный провайдер."""
    provider = settings.EMBEDDING_PROVIDER
    if provider == "hash":
        from app.integrations.embeddings.hash import embed_text as _hash_embed

        return _hash_embed(text)
    if provider == "openai":
        from app.integrations.embeddings.openai import embed_text as _openai_embed

        return await _openai_embed(text, budget=budget, timeout=timeout)
    raise ValueError(f"Unknown embedding provider: {provider}")
