import os
import logging
from typing import Sequence
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DocumentErrorCode, DocumentStatus, TaskType
from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.integrations.storage.paths import StorageCategory, build_object_key
from app.models.phase2 import KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.tasks.indexer import (
    chunk_document,
    embed_document,
    index_document,
    parse_document,
)
from app.tasks.tracker import record_task_enqueued

logger = logging.getLogger(__name__)

PROCESSING_STATUSES = {
    DocumentStatus.PARSING,
    DocumentStatus.PARSED,
    DocumentStatus.CHUNKING,
    DocumentStatus.CHUNKED,
    DocumentStatus.EMBEDDING,
    DocumentStatus.INDEXING,
}

_CODE_TO_STATUS = {
    DocumentErrorCode.PARSE_ERROR: DocumentStatus.UPLOADED,
    DocumentErrorCode.CHUNK_ERROR: DocumentStatus.PARSED,
    DocumentErrorCode.EMBEDDING_FAILED: DocumentStatus.CHUNKED,
    DocumentErrorCode.INDEX_ERROR: DocumentStatus.EMBEDDED,
}

_PIPELINE_STAGE_TASK = {
    DocumentStatus.UPLOADED: parse_document,
    DocumentStatus.PARSED: chunk_document,
    DocumentStatus.CHUNKED: embed_document,
    DocumentStatus.EMBEDDING: index_document,
    DocumentStatus.EMBEDDED: index_document,
}


class KnowledgeService:
    """Центральный оркестратор бизнес-процессов базы знаний (RAG)."""

    def __init__(
        self,
        db_session: AsyncSession,
        storage_client,
        max_file_size: int,
        allowed_extensions: set[str],
    ) -> None:
        self.db = db_session
        self.storage_client = storage_client
        self.max_file_size = max_file_size
        self.allowed_extensions = allowed_extensions

    async def upload_document(
        self, customer_id: UUID, file: UploadFile
    ) -> KnowledgeDocument:
        filename = os.path.basename(file.filename or "unnamed_file")
        ext = os.path.splitext(filename)[1].lower()

        if ext not in self.allowed_extensions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Недопустимый формат файла. "
                    f"Допустимые форматы: {', '.join(sorted(self.allowed_extensions))}."
                ),
            )

        file_data = bytearray()
        while chunk := await file.read(1024 * 1024):
            file_data.extend(chunk)
            if len(file_data) > self.max_file_size:
                size_label = (
                    f"{self.max_file_size // (1024 * 1024)} MB"
                    if self.max_file_size >= 1024 * 1024
                    else (
                        f"{self.max_file_size // 1024} KB"
                        if self.max_file_size >= 1024
                        else f"{self.max_file_size} B"
                    )
                )
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Файл слишком большой. Максимальный размер: {size_label}.",
                )

        if ext == ".pdf" and not file_data.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл повреждён или расширение .pdf не соответствует реальному содержимому файла.",
            )
        elif ext == ".docx" and not file_data.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл повреждён или расширение .docx не соответствует реальному содержимому файла.",
            )

        dup_stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.customer_id == customer_id,
            KnowledgeDocument.file_name == filename,
        )
        dup_res = await self.db.execute(dup_stmt)
        if dup_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл с таким именем уже существует в базе знаний.",
            )

        document_id = uuid4()
        object_key = build_object_key(
            customer_id=customer_id,
            category=StorageCategory.KNOWLEDGE,
            file_name=filename,
            document_id=document_id,
        )
        try:
            await run_in_threadpool(
                self.storage_client.put_bytes,
                key=object_key,
                data=bytes(file_data),
                content_type=file.content_type or "application/octet-stream",
            )
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"S3 save error: {exc}",
            )

        doc = KnowledgeDocument(
            id=document_id,
            customer_id=customer_id,
            file_name=filename,
            file_path=object_key,
            status=DocumentStatus.UPLOADED,
            progress=0,
            chunk_count=0,
            embedded_chunk_count=0,
        )
        self.db.add(doc)

        try:
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:
            await self.db.rollback()
            logger.error(
                "DB commit failed for document metadata. Running S3 compensating cleanup: %s",
                db_exc,
            )
            try:
                await run_in_threadpool(
                    self.storage_client.delete_object, key=object_key
                )
            except StorageError as s3_exc:
                logger.critical(
                    "Failed to delete orphan S3 object %s: %s", object_key, s3_exc
                )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error registering document.",
            )

        try:
            await self._trigger_pipeline(doc)
        except Exception:
            logger.exception(
                "Failed to enqueue document pipeline. "
                "Document %s saved with status 'uploaded', "
                "pipeline not started.",
                doc.id,
            )

        return doc

    async def _trigger_pipeline(self, doc: KnowledgeDocument) -> None:

        task = _PIPELINE_STAGE_TASK[DocumentStatus(doc.status)].delay(
            document_id=str(doc.id),
            customer_id=str(doc.customer_id),
        )
        await record_task_enqueued(
            task_id=task.id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=doc.customer_id,
            resource_id=str(doc.id),
        )

    async def get_documents(self, customer_id: UUID) -> Sequence[KnowledgeDocument]:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.customer_id == customer_id
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def get_document_by_id(
        self, customer_id: UUID, document_id: UUID
    ) -> KnowledgeDocument:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.customer_id == customer_id,
            KnowledgeDocument.id == document_id,
        )
        result = await self.db.execute(stmt)
        doc = result.scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Документ не найден или у вас нет к нему доступа.",
            )
        return doc

    async def get_document_bytes(
        self, customer_id: UUID, document_id: UUID
    ) -> tuple[bytes, str]:
        """Возвращает байты исходного файла и его имя с проверкой tenant-изоляции."""
        doc = await self.get_document_by_id(customer_id, document_id)

        try:
            data = await run_in_threadpool(
                self.storage_client.get_bytes, key=doc.file_path
            )
        except ObjectNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Файл документа не найден в хранилище.",
            )
        except StorageError as exc:
            logger.error(f"Не удалось скачать объект {doc.file_path!r} из S3: {exc}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Внутренняя ошибка хранилища при скачивании файла.",
            )

        return data, doc.file_name

    async def delete_document(self, customer_id: UUID, document_id: UUID) -> None:
        doc = await self.get_document_by_id(customer_id, document_id)

        if doc.status in PROCESSING_STATUSES:
            await self._cancel_inflight_tasks(doc)

        if doc.parsed_artifact_path:
            try:
                await run_in_threadpool(
                    self.storage_client.delete_object, key=doc.parsed_artifact_path
                )
            except StorageError as exc:
                logger.error(
                    "Failed to delete parsed artifact %s for document %s: %s",
                    doc.parsed_artifact_path,
                    document_id,
                    exc,
                )

        try:
            await run_in_threadpool(
                self.storage_client.delete_object, key=doc.file_path
            )
        except StorageError as exc:
            logger.error(
                f"Failed to delete S3 object for document {document_id}: {exc}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete physical file. DB record preserved.",
            )

        await self.db.delete(doc)
        await self.db.commit()

    async def retry_document(
        self, customer_id: UUID, document_id: UUID
    ) -> KnowledgeDocument:
        """Перезапуск пайплайна обработки для документа в статусе failed."""
        doc = await self.get_document_by_id(customer_id, document_id)

        if doc.status != DocumentStatus.FAILED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Document is in '{doc.status}' status. Only 'failed' documents can be retried.",
            )

        doc.status = (
            _CODE_TO_STATUS[DocumentErrorCode(doc.error_code)]
            if doc.error_code is not None
            else DocumentStatus.UPLOADED
        )

        if doc.error_code in (
            DocumentErrorCode.PARSE_ERROR,
            DocumentErrorCode.CHUNK_ERROR,
        ):
            doc.chunk_count = 0
            doc.embedded_chunk_count = 0

        doc.error_code = None
        doc.error_message = None

        try:
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:
            await self.db.rollback()
            logger.error(
                "DB commit failed during retry reset for document %s: %s",
                document_id,
                db_exc,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error resetting document for retry.",
            )

        try:
            await self._trigger_pipeline(doc)
        except Exception:
            logger.exception(
                "Failed to enqueue document pipeline on retry. "
                "Document %s reset to 'uploaded', pipeline not started.",
                doc.id,
            )

        return doc

    async def _cancel_inflight_tasks(self, doc: KnowledgeDocument) -> None:
        """Revoke Celery tasks and mark BackgroundTask records as cancelled."""
        stmt = select(BackgroundTask).where(
            BackgroundTask.customer_id == doc.customer_id,
            BackgroundTask.resource_id == str(doc.id),
            BackgroundTask.type == TaskType.DOCUMENT_INDEXING.value,
            BackgroundTask.status.in_(["pending", "processing"]),
        )
        result = await self.db.execute(stmt)
        tasks = result.scalars().all()

        if not tasks:
            return

        try:
            from celery import current_app as celery_app

            for task in tasks:
                celery_app.control.revoke(task.id, terminate=True)
                task.status = "cancelled"
                task.finished_at = task.started_at  # preserve timing
        except Exception:
            logger.warning(
                "Failed to revoke Celery tasks for document %s", doc.id, exc_info=True
            )
        try:
            from app.tasks.tenant_limit import force_release_tenant_slot

            for task in tasks:
                await force_release_tenant_slot(
                    customer_id=str(doc.customer_id), owner_id=task.id
                )
        except Exception:
            logger.warning(
                "Failed to release tenant slot for document %s",
                doc.id,
                exc_info=True,
            )

        await self.db.flush()
