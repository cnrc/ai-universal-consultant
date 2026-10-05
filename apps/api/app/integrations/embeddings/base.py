from __future__ import annotations

from typing import Protocol


class EmbeddingProvider(Protocol):
    async def embed_batch(
        self, texts: list[str], *, budget=None, timeout=None
    ) -> list[list[float]]: ...

    async def embed_text(
        self, text: str, *, budget=None, timeout=None
    ) -> list[float]: ...

    @property
    def dimensions(self) -> int: ...

    @property
    def model(self) -> str: ...
