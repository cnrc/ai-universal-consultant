import asyncio
import logging
from uuid import UUID

from celery import shared_task
from sqlalchemy import select

from app.core.config import settings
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

            existing = await session.execute(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                )
            )
            for old_chunk in existing.scalars():
                await session.delete(old_chunk)
            await session.flush()

            for idx, content in enumerate(chunks):
                session.add(
                    KnowledgeChunk(
                        customer_id=cust_uuid,
                        document_id=doc_uuid,
                        chunk_index=idx,
                        content=content,
                        embedding=None,
                    )
                )

            await session.commit()

            embed_document_chunk.delay(document_id=document_id, customer_id=customer_id)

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
                    doc.status = "failed"
                    await session.commit()
            except Exception:
                await session.rollback()
            raise


async def _run_embedding(document_id: str, customer_id: str) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Документ %s не найден для customer %s", document_id, customer_id
            )
            return

        try:
            result = await session.execute(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                    KnowledgeChunk.embedding.is_(None),
                )
            )

            chunks = list(result.scalars().all())

            if not chunks:
                doc.status = "completed"
                await session.commit()
                return

            adapter = create_embedding_adapter()
            embeddings = await adapter.embed([c.content for c in chunks])

            for chunk, vector in zip(chunks, embeddings):
                chunk.embedding = vector
            doc.status = "completed"
            await session.commit()

        except Exception:
            await session.rollback()
            try:
                doc = await session.get(
                    KnowledgeDocument, doc_uuid, populate_existing=True
                )
                if doc is not None:
                    doc.status = "failed"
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


@shared_task(
    bind=True,
    name="tasks.embed_document_chunk",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
)
def embed_document_chunk(
    self,
    document_id: str,
    customer_id: str,
) -> str:
    asyncio.run(_run_embedding(document_id, customer_id))
    return f"Document {document_id} embedded successfully"
