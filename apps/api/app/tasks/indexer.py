import asyncio
import logging
from typing import Optional
from uuid import UUID

from celery import shared_task
from sqlalchemy import select

from app.core.config import settings
from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.db.session import SessionLocal
from app.integrations.storage.factory import get_storage_client
from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.tasks.chunker import chunk_text
from app.tasks.embeddings import create_embedding_adapter
from app.tasks.extractor import get_extractor
from app.tasks.tenant_limit import acquire_tenant_slot, release_tenant_slot
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)


async def _run_indexing(document_id: str, customer_id: str, task_id: str) -> None:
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

        tracker = TaskTracker(
            session,
            task_id,
            TaskType.DOCUMENT_INDEXING,
            cust_uuid,
            resource_id=str(doc_uuid),
        )
        await tracker.ensure_created()
        await tracker.start(TaskStage.EXTRACT)

        try:
            storage = get_storage_client()
            file_bytes = storage.get_bytes(key=doc.file_path)
            extractor = get_extractor(doc.file_name)
            raw_text = extractor.extract(file_bytes)
            await tracker.progress(30, TaskStage.CHUNK)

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

            await tracker.progress(50, TaskStage.EMBED)

            await session.commit()

            embed_document_chunk.delay(
                document_id=document_id, customer_id=customer_id, parent_task_id=task_id
            )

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
                    await tracker.fail(
                        TaskErrorCode.UNEXPECTED_ERROR,
                        "Indexing failed",
                        TaskStage.CHUNK,
                    )
                    await session.commit()
            except Exception:
                await session.rollback()
            raise


async def _run_embedding(
    document_id: str, customer_id: str, parent_task_id: str
) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            return

        tracker = TaskTracker(
            session,
            parent_task_id,
            TaskType.DOCUMENT_INDEXING,
            cust_uuid,
            resource_id=str(doc_uuid),
        )
        await tracker.ensure_created()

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
                await tracker.complete(TaskStage.EMBED)
                await session.commit()
                return

            adapter = create_embedding_adapter()
            embeddings = await adapter.embed([c.content for c in chunks])

            for i, (chunk, vector) in enumerate(zip(chunks, embeddings)):
                chunk.embedding = vector
                if i % 20 == 0:
                    await tracker.progress(
                        round(i / len(chunks) * 100), TaskStage.EMBED
                    )
            doc.status = "completed"
            await tracker.complete(TaskStage.EMBED)
            await session.commit()

        except Exception:
            await session.rollback()
            try:
                doc = await session.get(
                    KnowledgeDocument, doc_uuid, populate_existing=True
                )
                if doc is not None:
                    doc.status = "failed"
                    await tracker.fail(
                        TaskErrorCode.UNEXPECTED_ERROR,
                        "Embedding failed",
                        TaskStage.EMBED,
                    )
                    await session.commit()
            except Exception:
                await session.rollback()
            raise


async def _mark_parent_terminal_failure(
    task_id: str,
    customer_id: str,
    document_id: str,
    stage: TaskStage,
    message: str,
    code: TaskErrorCode = TaskErrorCode.UNEXPECTED_ERROR,
) -> None:
    cust_uuid = UUID(customer_id)
    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, UUID(document_id))
        if doc is not None and doc.customer_id == cust_uuid:
            doc.status = "failed"
        tracker = TaskTracker(
            session,
            task_id,
            TaskType.DOCUMENT_INDEXING,
            cust_uuid,
            resource_id=document_id,
        )
        await tracker.ensure_created()
        await tracker.fail(code, message, stage)
        await session.commit()


@shared_task(
    bind=True,
    name="tasks.index_knowledge_document",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    time_limit=900,
    soft_time_limit=840,
)
def index_knowledge_document(
    self,
    document_id: str,
    customer_id: str,
) -> str:
    if not asyncio.run(acquire_tenant_slot(customer_id)):
        raise self.retry(countdown=15, max_retries=40)
    try:
        asyncio.run(_run_indexing(document_id, customer_id, task_id=self.request.id))
        return f"Document {document_id} indexed successfully"
    except self.MaxRetriesExceededError:
        try:
            asyncio.run(
                _mark_parent_terminal_failure(
                    self.request.id,
                    customer_id,
                    document_id,
                    TaskStage.EXTRACT,
                    "Индексация не выполнена: превышен лимит повторов",
                )
            )
        except Exception:
            logger.exception(
                "Не удалось пометить задачу %s как failed", self.request.id
            )
        raise
    finally:
        asyncio.run(release_tenant_slot(customer_id))


@shared_task(
    bind=True,
    name="tasks.embed_document_chunk",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    time_limit=900,
    soft_time_limit=840,
)
def embed_document_chunk(
    self,
    document_id: str,
    customer_id: str,
    parent_task_id: Optional[str] = None,
) -> str:
    tid = parent_task_id or self.request.id
    try:
        if not asyncio.run(acquire_tenant_slot(customer_id)):
            raise self.retry(countdown=15, max_retries=40)
        asyncio.run(_run_embedding(document_id, customer_id, tid))
        return f"Document {document_id} embedded successfully"
    except self.MaxRetriesExceededError:
        asyncio.run(
            _mark_parent_terminal_failure(
                tid,
                customer_id,
                document_id,
                TaskStage.EMBED,
                "Embedding не выполнен: превышен лимит повторов",
            )
        )
        raise
    finally:
        asyncio.run(release_tenant_slot(customer_id))
