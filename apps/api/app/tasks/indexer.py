import asyncio
import hashlib
import logging
import time
from datetime import datetime, timezone
from typing import NoReturn, Optional
from uuid import UUID

from app.integrations.storage.paths import PARSED_ARTIFACT_SUFFIX
from celery import shared_task
from celery.exceptions import MaxRetriesExceededError, Retry
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.core.enums import (
    DocumentErrorCode,
    DocumentStatus,
    TaskErrorCode,
    TaskStage,
    TaskType,
)
from app.core.request_context import TimeBudget
from app.db.session import SessionLocal
from app.integrations.storage.factory import get_storage_client
from app.models.phase2 import KnowledgeChunk, KnowledgeDocument
from app.tasks.chunker import chunk_text, get_chunking_version
from app.tasks.embeddings import create_embedding_adapter
from app.tasks.extractor import get_extractor, get_parser_version
from app.tasks.outbox import (
    STAGE_TASK_CHUNK,
    STAGE_TASK_EMBED,
    STAGE_TASK_INDEX,
    dispatch_entries,
    enqueue_stage,
)
from app.tasks.tenant_limit import TenantSlotUnavailableError, tenant_slot
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)


def _compute_content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _current_embedding_meta() -> dict:
    return {
        "provider": settings.EMBEDDING_PROVIDER,
        "model": settings.EMBEDDING_MODEL,
        "version": settings.EMBEDDING_VERSION,
        "dimensions": settings.EMBEDDING_DIMENSIONS,
    }


def _current_chunking_meta() -> dict:
    return {
        "version": get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        ),
        "size": settings.KNOWLEDGE_CHUNK_SIZE,
        "overlap": settings.KNOWLEDGE_CHUNK_OVERLAP,
    }


def _is_vectorization_up_to_date(
    doc: KnowledgeDocument,
    embed_meta: dict,
    chunk_meta: dict,
    expected_content_hash: str | None = None,
) -> bool:
    """Контент и версии алгоритмов не изменились — векторизацию можно пропустить."""
    if not doc.content_hash:
        return False
    if not doc.active_document_version:
        return False
    if doc.active_document_version != doc.document_version:
        return False
    if expected_content_hash is not None and doc.content_hash != expected_content_hash:
        return False
    matches = (
        doc.embedding_provider == embed_meta["provider"]
        and doc.embedding_model == embed_meta["model"]
        and doc.embedding_version == embed_meta["version"]
        and doc.chunking_version == chunk_meta["version"]
    )
    return bool(matches)


_STAGE_TO_CODE = {
    TaskStage.PARSE: DocumentErrorCode.PARSE_ERROR,
    TaskStage.CHUNK: DocumentErrorCode.CHUNK_ERROR,
    TaskStage.EMBED: DocumentErrorCode.EMBEDDING_FAILED,
    TaskStage.INDEX: DocumentErrorCode.INDEX_ERROR,
}


async def _is_document_cancellable(
    session, doc_uuid: UUID, cust_uuid: UUID, expected_statuses: tuple
) -> bool:
    """Re-fetch document and return True if it was deleted or left the expected pipeline."""
    doc = await session.get(KnowledgeDocument, doc_uuid, populate_existing=True)
    if doc is None or doc.customer_id != cust_uuid:
        return True
    if doc.status not in expected_statuses:
        return True
    return False


async def _mark_parent_terminal_failure(
    task_id: str,
    customer_id: str,
    document_id: str,
    stage: TaskStage,
    message: str,
    code: TaskErrorCode = TaskErrorCode.UNEXPECTED_ERROR,
    child_task_id: str | None = None,
) -> None:
    cust_uuid = UUID(customer_id)
    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, UUID(document_id))
        if doc is not None and doc.customer_id == cust_uuid:
            doc.status = DocumentStatus.FAILED.value
            doc.error_code = _STAGE_TO_CODE[stage]
            doc.error_message = message
            doc.finished_at = datetime.now(timezone.utc)
        tracker = TaskTracker(
            session=session,
            task_id=task_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=cust_uuid,
            resource_id=document_id,
            mirror_ids=(child_task_id,) if child_task_id else (),
        )
        await tracker.ensure_created()
        await tracker.fail(
            code=code,
            message=message,
            stage=stage,
        )
        await session.commit()


def _retry_or_mark_terminal_failure(
    task,
    exc: Exception,
    *,
    stage: TaskStage,
    terminal_message: str,
    task_id: str,
    customer_id: str,
    document_id: str,
) -> NoReturn:
    """Retry the task, or finalize the document once retries are exhausted.

    Celery's Task.retry(exc=...) re-raises ``exc`` itself instead of
    MaxRetriesExceededError when the limit is reached
    (celery/app/task.py: ``retries > max_retries`` → ``raise_with_context(exc)``),
    so exhaustion is detected explicitly from request.retries *before*
    scheduling a retry. Without this check the document would stay stuck in
    its current pipeline status after the final failed attempt.

    Retry (raised by tenant_slot while waiting for a slot) is celery's own
    "already re-scheduled" signal: it must propagate untouched — calling
    task.retry() again would publish a duplicate message.
    """
    if isinstance(exc, Retry):
        raise exc
    max_retries = task.max_retries
    retries_exhausted = isinstance(exc, MaxRetriesExceededError) or (
        max_retries is not None and task.request.retries >= max_retries
    )
    if retries_exhausted:
        try:
            asyncio.run(
                _mark_parent_terminal_failure(
                    task_id=task_id,
                    child_task_id=task.request.id,
                    customer_id=customer_id,
                    document_id=document_id,
                    stage=stage,
                    message=terminal_message,
                )
            )
        except Exception:
            logger.exception(
                "Failed to mark document %s as failed after retry exhaustion",
                document_id,
            )
        raise exc
    raise task.retry(exc=exc)


async def _complete_child_task_row(
    task_id: str, customer_id: str, document_id: str
) -> None:
    """Финализировать собственную child-строку BackgroundTask после успешного stage.

    Child-строка (создана dispatcher'ом outbox через record_task_enqueued со
    статусом pending) соответствует собственному Celery id stage-задачи. Без
    явной финализации она навсегда оставалась бы pending, ломая мониторинг и
    делая cancellation непредсказуемым. Уже терминальные строки
    (failed/cancelled) не перезаписываются.
    """
    try:
        async with SessionLocal() as session:
            tracker = TaskTracker(
                session=session,
                task_id=task_id,
                type=TaskType.DOCUMENT_INDEXING,
                customer_id=UUID(customer_id),
                resource_id=document_id,
            )
            await tracker.complete_if_active()
            await session.commit()
    except Exception:
        logger.warning(
            "Failed to mark child task %s as completed", task_id, exc_info=True
        )


@shared_task(
    bind=True,
    name="tasks.parse_document",
    max_retries=3,
    default_retry_delay=60,
    time_limit=600,
    soft_time_limit=540,
)
def parse_document(self, document_id: str, customer_id: str) -> str:
    async def _process() -> None:
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _run_parsing(
                document_id=document_id,
                customer_id=customer_id,
                task_id=self.request.id,
            )

    try:
        asyncio.run(_process())
        return f"Document {document_id} parsed successfully"
    except TenantSlotUnavailableError as exc:
        asyncio.run(
            _mark_parent_terminal_failure(
                task_id=self.request.id,
                child_task_id=self.request.id,
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.PARSE,
                code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
                message=str(exc),
            )
        )
        raise
    except Exception as exc:
        _retry_or_mark_terminal_failure(
            self,
            exc,
            stage=TaskStage.PARSE,
            terminal_message="Parsing not complete: repetition limit exceeded",
            task_id=self.request.id,
            customer_id=customer_id,
            document_id=document_id,
        )


async def _run_parsing(document_id: str, customer_id: str, task_id: str) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Document %s not found for customer %s", document_id, customer_id
            )
            return

        if doc.status not in {DocumentStatus.UPLOADED, DocumentStatus.PARSING}:
            logger.info(
                "Document %s in status %s, skipping parsing", document_id, doc.status
            )
            return

        doc.status = DocumentStatus.PARSING
        doc.started_at = doc.started_at or datetime.now(timezone.utc)
        await session.commit()

        tracker = TaskTracker(
            session=session,
            task_id=task_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=cust_uuid,
            resource_id=str(doc_uuid),
        )
        await tracker.ensure_created()
        await tracker.start(TaskStage.PARSE)

        try:
            if await _is_document_cancellable(
                session, doc_uuid, cust_uuid, (DocumentStatus.PARSING,)
            ):
                logger.info(
                    "Document %s cancelled or deleted before parse write, aborting",
                    document_id,
                )
                return

            storage = get_storage_client()
            file_bytes = storage.get_bytes(doc.file_path)
            extractor = get_extractor(doc.file_name)
            raw_text = extractor.extract(file_bytes)

            artifact_key = doc.file_path + PARSED_ARTIFACT_SUFFIX
            storage.put_bytes(
                key=artifact_key,
                data=raw_text.encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )

            doc.parsed_artifact_path = artifact_key
            doc.parser_version = get_parser_version()
            doc.parsed_at = datetime.now(timezone.utc)
            doc.status = DocumentStatus.PARSED
            doc.progress = 25
            await tracker.progress(percent=25, stage=TaskStage.PARSE)

            # Статус и обязательство запустить следующую стадию фиксируются
            # одной транзакцией: окно «commit прошёл, publish упал» не существует.
            entry_id = await enqueue_stage(
                session,
                document_id=doc_uuid,
                customer_id=cust_uuid,
                task_name=STAGE_TASK_CHUNK,
                payload={
                    "document_id": document_id,
                    "customer_id": customer_id,
                    "parent_task_id": task_id,
                },
            )
            await session.commit()

            # Fast path: публикуем сразу, не дожидаясь тика beat.
            await dispatch_entries(session, [entry_id])
        except Exception:
            raise


@shared_task(
    bind=True,
    name="tasks.chunk_document",
    max_retries=3,
    default_retry_delay=60,
    time_limit=600,
    soft_time_limit=540,
)
def chunk_document(
    self, document_id: str, customer_id: str, parent_task_id: Optional[str] = None
) -> str:
    child_id: str = self.request.id
    tid: str = parent_task_id or child_id

    async def _process() -> None:
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _run_chunking(
                document_id=document_id,
                customer_id=customer_id,
                parent_task_id=tid,
                task_id=child_id,
            )

    try:
        asyncio.run(_process())
        if child_id and child_id != tid:
            asyncio.run(_complete_child_task_row(child_id, customer_id, document_id))
        return f"Document {document_id} chunked successfully"
    except TenantSlotUnavailableError as exc:
        asyncio.run(
            _mark_parent_terminal_failure(
                task_id=tid,
                child_task_id=child_id,
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.CHUNK,
                code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
                message=str(exc),
            )
        )
        raise
    except Exception as exc:
        _retry_or_mark_terminal_failure(
            self,
            exc,
            stage=TaskStage.CHUNK,
            terminal_message="Chunking not complete: repetition limit exceeded",
            task_id=tid,
            customer_id=customer_id,
            document_id=document_id,
        )


async def _run_chunking(
    document_id: str,
    customer_id: str,
    parent_task_id: str,
    task_id: str | None = None,
) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)
    own_id = task_id or parent_task_id

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Document %s not found for customer %s", document_id, customer_id
            )
            return

        if doc.status not in {DocumentStatus.PARSED, DocumentStatus.CHUNKING}:
            logger.info(
                "Document %s in status %s, skipping chunking", document_id, doc.status
            )
            return

        doc.status = DocumentStatus.CHUNKING
        await session.commit()

        tracker = TaskTracker(
            session=session,
            task_id=own_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=cust_uuid,
            resource_id=str(doc_uuid),
            mirror_ids=(parent_task_id,),
        )
        await tracker.ensure_created()
        await tracker.start(TaskStage.CHUNK)

        try:
            storage = get_storage_client()

            # issue #72: reuse artifact только при неизменном parser_version
            parser_version = get_parser_version()
            if doc.parsed_artifact_path and doc.parser_version == parser_version:
                raw_text = storage.get_bytes(doc.parsed_artifact_path).decode("utf-8")
            else:
                file_bytes = storage.get_bytes(doc.file_path)
                raw_text = get_extractor(doc.file_name).extract(file_bytes)
                if doc.parsed_artifact_path:
                    storage.put_bytes(
                        key=doc.parsed_artifact_path,
                        data=raw_text.encode("utf-8"),
                        content_type="text/plain; charset=utf-8",
                    )
                    doc.parser_version = parser_version

            if await _is_document_cancellable(
                session, doc_uuid, cust_uuid, (DocumentStatus.CHUNKING,)
            ):
                logger.info(
                    "Document %s cancelled or deleted before chunk write, aborting",
                    document_id,
                )
                return

            embed_meta = _current_embedding_meta()
            chunk_meta = _current_chunking_meta()
            new_content_hash = _compute_content_hash(raw_text)

            if _is_vectorization_up_to_date(
                doc, embed_meta, chunk_meta, expected_content_hash=new_content_hash
            ):
                logger.info(
                    "Chunking skipped: content and algorithm versions unchanged "
                    "for document %s",
                    document_id,
                )
                doc.status = DocumentStatus.CHUNKED
                doc.progress = 50
                await tracker.progress(percent=50, stage=TaskStage.CHUNK)
                entry_id = await enqueue_stage(
                    session,
                    document_id=doc_uuid,
                    customer_id=cust_uuid,
                    task_name=STAGE_TASK_EMBED,
                    payload={
                        "document_id": document_id,
                        "customer_id": customer_id,
                        "parent_task_id": parent_task_id,
                    },
                )
                await session.commit()
                await dispatch_entries(session, [entry_id])
                return

            chunks = chunk_text(
                text=raw_text,
                chunk_size=settings.KNOWLEDGE_CHUNK_SIZE,
                overlap=settings.KNOWLEDGE_CHUNK_OVERLAP,
            )

            chunk_ver = chunk_meta["version"]

            active_ver = doc.active_document_version
            if active_ver is None:
                target_version = doc.document_version or 1
            else:
                target_version = doc.document_version or active_ver
                if target_version == active_ver:
                    target_version = active_ver + 1

            if active_ver is None:
                await session.execute(
                    delete(KnowledgeChunk).where(
                        KnowledgeChunk.customer_id == cust_uuid,
                        KnowledgeChunk.document_id == doc_uuid,
                    )
                )
            else:
                await session.execute(
                    delete(KnowledgeChunk).where(
                        KnowledgeChunk.customer_id == cust_uuid,
                        KnowledgeChunk.document_id == doc_uuid,
                        KnowledgeChunk.document_version == target_version,
                    )
                )
            await session.flush()

            source = doc.source_url or doc.file_name
            for chunk in chunks:
                session.add(
                    KnowledgeChunk(
                        customer_id=cust_uuid,
                        document_id=doc_uuid,
                        chunk_index=chunk.chunk_index,
                        content=chunk.content,
                        embedding=None,
                        embedding_version=None,
                        document_version=target_version,
                        page=chunk.page,
                        section=chunk.section,
                        heading=chunk.heading,
                        source=source,
                        token_count=chunk.token_count,
                    )
                )

            doc.document_version = target_version
            doc.chunk_count = len(chunks)
            doc.chunking_version = chunk_ver
            doc.content_hash = new_content_hash
            doc.status = DocumentStatus.CHUNKED
            doc.progress = 50
            await tracker.progress(percent=50, stage=TaskStage.CHUNK)

            # Статус и обязательство запустить следующую стадию фиксируются
            # одной транзакцией: окно «commit прошёл, publish упал» не существует.
            entry_id = await enqueue_stage(
                session,
                document_id=doc_uuid,
                customer_id=cust_uuid,
                task_name=STAGE_TASK_EMBED,
                payload={
                    "document_id": document_id,
                    "customer_id": customer_id,
                    "parent_task_id": parent_task_id,
                },
            )
            await session.commit()

            # Fast path: публикуем сразу, не дожидаясь тика beat.
            await dispatch_entries(session, [entry_id])

        except Exception:
            raise


@shared_task(
    bind=True,
    name="tasks.embed_document",
    max_retries=3,
    default_retry_delay=60,
    time_limit=900,
    soft_time_limit=840,
)
def embed_document(
    self,
    document_id: str,
    customer_id: str,
    parent_task_id: Optional[str] = None,
) -> str:
    child_id: str = self.request.id
    tid: str = parent_task_id or child_id

    async def _process():
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _run_embedding(
                document_id=document_id,
                customer_id=customer_id,
                parent_task_id=tid,
                task_id=child_id,
            )

    try:
        asyncio.run(_process())
        if child_id and child_id != tid:
            asyncio.run(_complete_child_task_row(child_id, customer_id, document_id))
        return f"Document {document_id} embedded successfully"
    except TenantSlotUnavailableError as exc:
        asyncio.run(
            _mark_parent_terminal_failure(
                task_id=tid,
                child_task_id=child_id,
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.EMBED,
                code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
                message=str(exc),
            )
        )
        raise
    except Exception as exc:
        _retry_or_mark_terminal_failure(
            self,
            exc,
            stage=TaskStage.EMBED,
            terminal_message="Embedding not complete: repetition limit exceeded",
            task_id=tid,
            customer_id=customer_id,
            document_id=document_id,
        )


async def _run_embedding(
    document_id: str,
    customer_id: str,
    parent_task_id: str,
    task_id: str | None = None,
) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)
    budget = TimeBudget(settings.BACKGROUND_REQUEST_BUDGET)
    own_id = task_id or parent_task_id

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Document %s not found for customer %s", document_id, customer_id
            )
            return

        if doc.status not in {DocumentStatus.CHUNKED, DocumentStatus.EMBEDDING}:
            logger.info(
                "Document %s in status %s, skipping embedding", document_id, doc.status
            )
            return

        doc.status = DocumentStatus.EMBEDDING
        await session.commit()

        tracker = TaskTracker(
            session=session,
            task_id=own_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=cust_uuid,
            resource_id=str(doc_uuid),
            mirror_ids=(parent_task_id,),
        )
        await tracker.ensure_created()
        await tracker.start(TaskStage.EMBED)

        try:
            embed_meta = _current_embedding_meta()
            chunk_meta = _current_chunking_meta()
            target_version = doc.document_version or 1

            if await _is_document_cancellable(
                session, doc_uuid, cust_uuid, (DocumentStatus.EMBEDDING,)
            ):
                logger.info(
                    "Document %s cancelled or deleted before embedding, aborting",
                    document_id,
                )
                return

            if _is_vectorization_up_to_date(doc, embed_meta, chunk_meta):
                logger.info(
                    "Vectorization skipped: content_hash and algorithm versions "
                    "match for document %s",
                    document_id,
                )
                await session.refresh(doc)
                doc.status = DocumentStatus.EMBEDDED
                doc.progress = 75
                await tracker.progress(percent=75, stage=TaskStage.EMBED)
                entry_id = await enqueue_stage(
                    session,
                    document_id=doc_uuid,
                    customer_id=cust_uuid,
                    task_name=STAGE_TASK_INDEX,
                    payload={
                        "document_id": document_id,
                        "customer_id": customer_id,
                        "parent_task_id": parent_task_id,
                    },
                )
                await session.commit()
                await dispatch_entries(session, [entry_id])
                return

            total_chunks = (
                await session.scalar(
                    select(func.count())
                    .select_from(KnowledgeChunk)
                    .where(
                        KnowledgeChunk.customer_id == cust_uuid,
                        KnowledgeChunk.document_id == doc_uuid,
                        KnowledgeChunk.document_version == target_version,
                    )
                )
                or 0
            )

            adapter = create_embedding_adapter()
            started_at = time.monotonic()

            pending = await session.execute(
                select(KnowledgeChunk)
                .where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                    KnowledgeChunk.document_version == target_version,
                    KnowledgeChunk.embedding.is_(None),
                )
                .order_by(KnowledgeChunk.chunk_index)
            )
            chunks = list(pending.scalars().all())

            if not chunks:
                doc.status = DocumentStatus.EMBEDDED
                doc.embedded_chunk_count = total_chunks
                doc.progress = 75
                await tracker.progress(percent=75, stage=TaskStage.EMBED)
                entry_id = await enqueue_stage(
                    session,
                    document_id=doc_uuid,
                    customer_id=cust_uuid,
                    task_name=STAGE_TASK_INDEX,
                    payload={
                        "document_id": document_id,
                        "customer_id": customer_id,
                        "parent_task_id": parent_task_id,
                    },
                )
                await session.commit()
                await dispatch_entries(session, [entry_id])
                return

            embedded_now = 0
            batches_done = 0

            async for batch_results in adapter.iter_embed_batches(
                [c.content for c in chunks], budget=budget
            ):
                for idx, vector in batch_results:
                    chunk = chunks[idx]
                    chunk.embedding = vector
                    chunk.embedding_version = embed_meta["version"]
                await session.flush()
                embedded_now += len(batch_results)
                batches_done += 1
                doc.embedded_chunk_count = embedded_now
                await session.commit()

            elapsed = time.monotonic() - started_at
            logger.info(
                "vectorization_metrics",
                extra={
                    "document_id": document_id,
                    "customer_id": customer_id,
                    "document_version": target_version,
                    "chunks_total": total_chunks,
                    "chunks_embedded": embedded_now,
                    "batches_total": batches_done,
                    "batch_size": settings.EMBEDDING_BATCH_SIZE,
                    "concurrency": settings.EMBEDDING_MAX_CONCURRENCY,
                    "embedding_provider": embed_meta["provider"],
                    "embedding_model": embed_meta["model"],
                    "total_time_seconds": round(elapsed, 3),
                    "chunks_per_second": round(
                        (
                            (total_chunks / elapsed)
                            if elapsed > 0
                            else float(total_chunks)
                        ),
                        2,
                    ),
                },
            )

            doc.embedding_provider = embed_meta["provider"]
            doc.embedding_model = embed_meta["model"]
            doc.embedding_version = embed_meta["version"]
            doc.chunking_version = chunk_meta["version"]
            doc.status = DocumentStatus.EMBEDDED
            doc.progress = 75
            await tracker.progress(percent=75, stage=TaskStage.EMBED)

            # Статус и обязательство запустить следующую стадию фиксируются
            # одной транзакцией: окно «commit прошёл, publish упал» не существует.
            entry_id = await enqueue_stage(
                session,
                document_id=doc_uuid,
                customer_id=cust_uuid,
                task_name=STAGE_TASK_INDEX,
                payload={
                    "document_id": document_id,
                    "customer_id": customer_id,
                    "parent_task_id": parent_task_id,
                },
            )
            await session.commit()

            # Fast path: публикуем сразу, не дожидаясь тика beat.
            await dispatch_entries(session, [entry_id])

        except Exception:
            raise


@shared_task(
    bind=True,
    name="tasks.index_document",
    max_retries=3,
    default_retry_delay=60,
    time_limit=300,
    soft_time_limit=240,
)
def index_document(
    self, document_id: str, customer_id: str, parent_task_id: Optional[str] = None
) -> str:
    child_id: str = self.request.id
    tid: str = parent_task_id or child_id

    async def _process():
        async with tenant_slot(customer_id=customer_id, task=self):
            return await _run_indexing(
                document_id=document_id,
                customer_id=customer_id,
                task_id=tid,
                child_task_id=child_id,
            )

    try:
        asyncio.run(_process())
        if child_id and child_id != tid:
            asyncio.run(_complete_child_task_row(child_id, customer_id, document_id))
        return f"Document {document_id} ready"
    except TenantSlotUnavailableError as exc:
        asyncio.run(
            _mark_parent_terminal_failure(
                task_id=tid,
                child_task_id=child_id,
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.INDEX,
                code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
                message=str(exc),
            )
        )
        raise
    except Exception as exc:
        _retry_or_mark_terminal_failure(
            self,
            exc,
            stage=TaskStage.INDEX,
            terminal_message="Indexing not complete: repetition limit exceeded",
            task_id=tid,
            customer_id=customer_id,
            document_id=document_id,
        )


async def _run_indexing(
    document_id: str,
    customer_id: str,
    task_id: str,
    child_task_id: str | None = None,
) -> None:
    doc_uuid = UUID(document_id)
    cust_uuid = UUID(customer_id)
    own_id = child_task_id or task_id

    async with SessionLocal() as session:
        doc = await session.get(KnowledgeDocument, doc_uuid)
        if doc is None or doc.customer_id != cust_uuid:
            logger.error(
                "Document %s not found for customer %s", document_id, customer_id
            )
            return

        if doc.status not in {DocumentStatus.EMBEDDED, DocumentStatus.INDEXING}:
            logger.info(
                "Document %s in status %s, skipping indexing", document_id, doc.status
            )
            return

        doc.status = DocumentStatus.INDEXING
        await session.commit()

        tracker = TaskTracker(
            session=session,
            task_id=own_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=cust_uuid,
            resource_id=str(doc_uuid),
            mirror_ids=(task_id,),
        )
        await tracker.ensure_created()
        await tracker.start(TaskStage.INDEX)

        try:
            target_version = doc.document_version or 1
            result = await session.execute(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                    KnowledgeChunk.document_version == target_version,
                    KnowledgeChunk.embedding.is_(None),
                )
            )
            unembedded = result.scalar() or 0
            if unembedded:
                raise RuntimeError(f"{unembedded} chunks without embeddings")

            if await _is_document_cancellable(
                session, doc_uuid, cust_uuid, (DocumentStatus.INDEXING,)
            ):
                logger.info(
                    "Document %s cancelled or deleted before index finalize, aborting",
                    document_id,
                )
                return

            doc.active_document_version = target_version
            doc.status = DocumentStatus.READY
            doc.progress = 100
            doc.finished_at = datetime.now(timezone.utc)
            await tracker.complete(TaskStage.INDEX)
            await session.commit()

            await session.execute(
                delete(KnowledgeChunk).where(
                    KnowledgeChunk.customer_id == cust_uuid,
                    KnowledgeChunk.document_id == doc_uuid,
                    KnowledgeChunk.document_version != target_version,
                )
            )
            await session.commit()
        except Exception:
            raise
