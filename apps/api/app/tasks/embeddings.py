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
    async def embed(self, texts: list[str]) -> list[list[float]]:
        tasks = [embed_text(t) for t in texts]
        return await asyncio.gather(*tasks)

    async def embed_one(self, text: str) -> list[float]:
        return await embed_text(text)


def create_embedding_adapter() -> EmbeddingAdapter:
    logger.info(
        "Создан EmbeddingAdapter для провайдера %s", settings.EMBEDDING_PROVIDER
    )
    return EmbeddingAdapterImpl()
