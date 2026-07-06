import asyncio
import logging
from abc import ABC, abstractmethod

from app.core.config import settings
from app.integrations.embeddings import embed_text

logger = logging.getLogger(__name__)


class EmbeddingAdapter(ABC):
    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def embed_one(self, text: str) -> list[float]: ...


class EmbeddingAdapterImpl(EmbeddingAdapter):
    def __init__(self) -> None:
        self._semaphore = asyncio.Semaphore(settings.EMBEDDING_MAX_CONCURRENCY)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async def _limited(t: str) -> list[float]:
            async with self._semaphore:
                return await embed_text(t)

        tasks = [_limited(t) for t in texts]
        return await asyncio.gather(*tasks)

    async def embed_one(self, text: str) -> list[float]:
        async with self._semaphore:
            return await embed_text(text)


def create_embedding_adapter() -> EmbeddingAdapter:
    logger.info(
        "Создан EmbeddingAdapter для провайдера %s", settings.EMBEDDING_PROVIDER
    )
    return EmbeddingAdapterImpl()
