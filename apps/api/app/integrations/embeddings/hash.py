from __future__ import annotations

import hashlib

from app.core.config import settings


def _hash_embed(text: str, dimensions: int | None = None) -> list[float]:
    """Детерминированный embedding для тестирования."""
    dims = dimensions or settings.EMBEDDING_DIMENSIONS
    vector: list[float] = [0.0] * dims
    for i in range(dims):
        h = hashlib.sha256(f"{text}:{i}".encode("utf-8")).digest()
        vector[i] = (int.from_bytes(h[:8], "little") - 2**63) / 2**63
    norm = sum(v * v for v in vector) ** 0.5
    if norm == 0:
        return vector
    return [v / norm for v in vector]


def embed_text(text: str, dimensions: int | None = None) -> list[float]:
    """Получить hash-embedding для текста."""
    return _hash_embed(text, dimensions)


async def embed_batch(
    texts: list[str], *, budget=None, timeout=None, dimensions: int | None = None
) -> list[list[float]]:
    """Получить hash-embeddings для батча текстов."""
    if not texts:
        return []
    return [embed_text(t, dimensions=dimensions) for t in texts]
