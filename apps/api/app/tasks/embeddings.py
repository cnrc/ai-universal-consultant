import hashlib
import logging
import random
from abc import ABC, abstractmethod

from app.core.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSION = 1536


class EmbeddingAdapter(ABC):
    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...

    @abstractmethod
    def embed_one(self, text: str) -> list[float]:
        ...


class HashEmbeddingAdapter(EmbeddingAdapter):
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]

    def embed_one(self, text: str) -> list[float]:
        seed = hashlib.sha256(text.encode("utf-8")).digest()
        rng = random.Random(seed)
        return [rng.uniform(-1.0, 1.0) for _ in range(EMBEDDING_DIMENSION)]


def create_embedding_adapter() -> EmbeddingAdapter:
    provider = settings.EMBEDDING_PROVIDER
    if provider == "hash":
        logger.info("Используется HashEmbeddingAdapter (для разработки)")
        return HashEmbeddingAdapter()
    raise ValueError(f"Неподдерживаемый провайдер эмбеддингов: {provider}")
