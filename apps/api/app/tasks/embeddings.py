import asyncio
import logging
import weakref
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Iterable

from app.core.config import settings
from app.core.request_context import TimeBudget
from app.integrations.embeddings import embed_batch as provider_embed_batch
from app.integrations.embeddings import embed_text

logger = logging.getLogger(__name__)

_worker_semaphores: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()


def _worker_semaphore() -> asyncio.Semaphore:
    """Общий лимит одновременных запросов к embedding API на worker.

    Один семафор на event loop: все адаптеры в одном loop делят лимит
    EMBEDDING_CONCURRENCY_PER_WORKER, вместо того чтобы ограничивать себя
    каждый отдельно. WeakKeyDictionary не удерживает завершённый loop
    в памяти после окончания задачи.
    """
    loop = asyncio.get_running_loop()
    semaphore = _worker_semaphores.get(loop)
    if semaphore is None:
        limit = (
            settings.EMBEDDING_CONCURRENCY_PER_WORKER
            or settings.EMBEDDING_MAX_CONCURRENCY
        )
        semaphore = asyncio.Semaphore(limit)
        _worker_semaphores[loop] = semaphore
    return semaphore


def split_into_batches(
    texts: Iterable[str],
    batch_size: int | None = None,
    max_chars: int | None = None,
) -> list[list[str]]:
    """Разбить тексты на батчи с учётом лимитов провайдера.

    Батч не превышает batch_size элементов, sum_chars (если задан) и
    max_tokens-оценку (если задана). Элемент больше лимита уходит в
    собственный батч, чтобы не терять текст.
    """
    size = batch_size or settings.EMBEDDING_BATCH_SIZE
    chars_limit = (
        max_chars if max_chars is not None else settings.EMBEDDING_BATCH_MAX_CHARS
    )
    tokens_limit = settings.EMBEDDING_BATCH_MAX_TOKENS
    char_ratio = 4.0

    batches: list[list[str]] = []
    current: list[str] = []
    current_chars = 0
    current_tokens = 0

    for text in texts:
        text_chars = len(text)
        text_tokens = int(text_chars / char_ratio) + 1

        would_exceed_items = len(current) + 1 > size
        would_exceed_chars = (
            chars_limit is not None and current_chars + text_chars > chars_limit
        )
        would_exceed_tokens = (
            tokens_limit is not None and current_tokens + text_tokens > tokens_limit
        )

        if current and (
            would_exceed_items or would_exceed_chars or would_exceed_tokens
        ):
            batches.append(current)
            current = []
            current_chars = 0
            current_tokens = 0

        current.append(text)
        current_chars += text_chars
        current_tokens += text_tokens

    if current:
        batches.append(current)

    return batches


class EmbeddingAdapter(ABC):
    @abstractmethod
    async def embed(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> list[list[float]]: ...

    @abstractmethod
    async def embed_batch(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> list[list[float]]: ...

    @abstractmethod
    def iter_embed_batches(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> AsyncIterator[list[tuple[int, list[float]]]]: ...

    @abstractmethod
    async def embed_one(
        self, text: str, budget: TimeBudget | None = None
    ) -> list[float]: ...


class EmbeddingAdapterImpl(EmbeddingAdapter):
    def __init__(self) -> None:
        self._semaphore = asyncio.Semaphore(settings.EMBEDDING_MAX_CONCURRENCY)

    async def _embed_provider_batch(
        self, batch_texts: list[str], budget: TimeBudget | None
    ) -> list[list[float]]:
        async with _worker_semaphore():
            async with self._semaphore:
                return await provider_embed_batch(batch_texts, budget=budget)

    async def embed_batch(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> list[list[float]]:
        if not texts:
            return []

        batches = split_into_batches(texts)
        results: list[list[float]] = []

        async def _run(batch_texts: list[str]) -> list[list[float]]:
            return await self._embed_provider_batch(batch_texts, budget)

        batch_results = await asyncio.gather(*[_run(b) for b in batches])
        for provider_result in batch_results:
            results.extend(provider_result)
        return results

    async def iter_embed_batches(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> AsyncIterator[list[tuple[int, list[float]]]]:
        """Последовательно отдаёт результаты по одному provider-батчу.

        Батчи обрабатываются последовательно, чтобы вызывающая сторона могла
        коммитить каждый батч отдельно: частичный сбой не теряет уже
        сохранённые embeddings и не дублирует их при повторе.
        """
        offset = 0
        for batch_texts in split_into_batches(texts):
            vectors = await self._embed_provider_batch(batch_texts, budget)
            indices = list(range(offset, offset + len(batch_texts)))
            offset += len(batch_texts)
            yield list(zip(indices, vectors))

    async def embed(
        self, texts: list[str], budget: TimeBudget | None = None
    ) -> list[list[float]]:
        return await self.embed_batch(texts, budget=budget)

    async def embed_one(
        self, text: str, budget: TimeBudget | None = None
    ) -> list[float]:
        async with _worker_semaphore():
            async with self._semaphore:
                return await embed_text(text, budget=budget)


def create_embedding_adapter() -> EmbeddingAdapter:
    logger.info(
        "Создан EmbeddingAdapter для провайдера %s", settings.EMBEDDING_PROVIDER
    )
    return EmbeddingAdapterImpl()
