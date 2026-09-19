from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DocumentStatus
from app.models.phase2 import KnowledgeChunk, KnowledgeDocument
from app.repositories.tenant import BaseTenantRepository


class RagRepository(BaseTenantRepository[KnowledgeChunk]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, KnowledgeChunk)

    async def similarity_search(
        self, query_embedding: list[float], top_k: int
    ) -> list[KnowledgeChunk]:
        distance = KnowledgeChunk.embedding.cosine_distance(query_embedding)

        ready_docs = (
            select(KnowledgeDocument.document_id)
            .where(KnowledgeDocument.customer_id == self.current_customer_id)
            .where(KnowledgeDocument.status == DocumentStatus.READY.value)
        )

        stmt = (
            select(KnowledgeChunk)
            .where(KnowledgeChunk.customer_id == self.current_customer_id)
            .where(KnowledgeChunk.embedding.is_not(None))
            .where(KnowledgeChunk.document_id.in_(ready_docs))
            .order_by(distance)
            .limit(top_k)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
