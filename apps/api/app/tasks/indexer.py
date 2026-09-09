import asyncio
import logging
from uuid import UUID

from celery import shared_task
from sqlalchemy import select

from app.core.config import settings
from app.core.request_context import TimeBudget
from app.db.session import SessionLocal
from app.integrations.storage.factory import get_storage_client
from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.tasks.chunker import chunk_text
from app.tasks.embeddings import create_embedding_adapter
from app.tasks.extractor import get_extractor

logger = logging.getLogger(__name__)


async def _run_indexing(document_id: str, customer_id: str) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)
    budget = TimeBudget(settings.BACKGROUND_REQUEST_BUDGET)

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Документ %s не найден для customer %s", document_id, customer_id
            )
            return

        doc.status = "processing"
        await session.flush()

        try:
            storage = get_storage_client()
            file_bytes = storage.get_bytes(key=doc.file_path)

            extractor = get_extractor(doc.file_name)
            raw_text = extractor.extract(file_bytes)

            chunks = chunk_text(
                raw_text,
                chunk_size=settings.KNOWLEDGE_CHUNK_SIZE,
                overlap=settings.KNOWLEDGE_CHUNK_OVERLAP,
            )

            adapter = create_embedding_adapter()
            embeddings = await adapter.embed(chunks, budget=budget)

            existing = await session.execute(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                )
            )
            for old_chunk in existing.scalars():
                await session.delete(old_chunk)
            await session.flush()

            for idx, (content, embedding) in enumerate(zip(chunks, embeddings)):
                session.add(
                    KnowledgeChunk(
                        customer_id=cust_uuid,
                        document_id=doc_uuid,
                        chunk_index=idx,
                        content=content,
                        embedding=embedding,
                    )
                )

            doc.status = "ready"
            await session.commit()

            logger.info(
                "Документ %s проиндексирован: %d чанков",
                document_id,
                len(chunks),
            )
        except Exception:
            await session.rollback()
            try:
                doc = await session.get(
                    KnowledgeDocument, doc_uuid, populate_existing=True
                )
                if doc is not None:
                    doc.status = "error"
                    await session.commit()
            except Exception:
                await session.rollback()
            raise


@shared_task(
    bind=True,
    name="tasks.index_knowledge_document",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
)
def index_knowledge_document(
    self,
    document_id: str,
    customer_id: str,
) -> str:
    asyncio.run(_run_indexing(document_id, customer_id))
    return f"Document {document_id} indexed successfully"
