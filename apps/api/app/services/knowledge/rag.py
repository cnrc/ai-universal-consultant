from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.request_context import TimeBudget
from app.integrations.embeddings import embed_text
from app.models.phase2 import KnowledgeChunk
from app.repositories.rag import RagRepository
from app.core.timing import timed


class RagService:
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = RagRepository(session, customer_id)

    async def similarity_search(
        self, query: str, top_k: int | None = None, budget: TimeBudget | None = None
    ) -> list[KnowledgeChunk]:
        """Семантический поиск по базе знаний."""
        k = top_k if top_k is not None else settings.RAG_TOP_K

        async with timed("embed_for_search"):
            embedding = await embed_text(query, budget=budget)

        async with timed("vector_search_db", top_k=k):
            if budget is not None:
                async with budget.enforce("vector_search_db"):
                    return await self._repo.similarity_search(embedding, k)
            return await self._repo.similarity_search(embedding, k)
