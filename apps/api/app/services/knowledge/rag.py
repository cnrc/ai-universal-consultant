from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.integrations.embeddings import embed_text
from app.models.phase2 import KnowledgeChunk
from app.repositories.rag import RagRepository


class RagService:
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = RagRepository(session, customer_id)

    async def similarity_search(
        self, query: str, top_k: int | None = None
    ) -> list[KnowledgeChunk]:
        k = top_k if top_k is not None else settings.RAG_TOP_K
        embedding = await embed_text(query)
        return await self._repo.similarity_search(embedding, k)
