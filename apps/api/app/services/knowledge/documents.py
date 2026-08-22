import os
import logging
from typing import Sequence
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskType
from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.integrations.storage.paths import StorageCategory, build_object_key
from app.models.phase2 import KnowledgeDocument
from app.tasks.tracker import record_task_enqueued

logger = logging.getLogger(__name__)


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
                detail=f"Недопустимый формат файла. Разрешены: {', '.join(self.allowed_extensions)}",
            )

        file_data = bytearray()
        while chunk := await file.read(1024 * 1024):
            file_data.extend(chunk)
            if len(file_data) > self.max_file_size:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Файл слишком большой. Максимальный размер: 10 МБ.",
                )

        if ext == ".pdf" and not file_data.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл поврежден или расширение .pdf не соответствует реальному содержимому.",
            )
        elif ext == ".docx" and not file_data.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл поврежден или расширение .docx не соответствует реальному содержимому.",
            )

        dup_stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.customer_id == customer_id,
            KnowledgeDocument.file_name == filename,
        )
        dup_res = await self.db.execute(dup_stmt)
        if dup_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл с таким именем уже загружен в вашу базу знаний.",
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
                detail=f"Ошибка физического сохранения в MinIO: {exc}",
            )

        doc = KnowledgeDocument(
            id=document_id,
            customer_id=customer_id,
            file_name=filename,
            file_path=object_key,
            status="pending",
        )
        self.db.add(doc)

        try:
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:
            await self.db.rollback()
            logger.error(
                f"БД упала при сохранении метаданных документа. Запускаем compensating cleanup для S3: {db_exc}"
            )
            try:
                await run_in_threadpool(
                    self.storage_client.delete_object, key=object_key
                )
            except StorageError as s3_exc:
                logger.critical(
                    f"Критическая ошибка: не удалось удалить orphan-файл {object_key} из S3: {s3_exc}"
                )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Внутренняя ошибка сервера при регистрации документа.",
            )

        try:
            await self._trigger_indexing(doc)
        except Exception:
            logger.exception(
                "Не удалось отправить задачу индексации в Celery. "
                "Документ %s сохранён со статусом 'pending', "
                "индексация не запущена.",
                doc.id,
            )

        return doc

    async def _trigger_indexing(self, doc: KnowledgeDocument) -> None:
        from app.tasks.indexer import index_knowledge_document

        task = await run_in_threadpool(
            index_knowledge_document.delay,
            document_id=str(doc.id),
            customer_id=str(doc.customer_id),
        )
        await record_task_enqueued(
            task.id,
            TaskType.DOCUMENT_INDEXING,
            doc.customer_id,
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

        try:
            await run_in_threadpool(
                self.storage_client.delete_object, key=doc.file_path
            )
        except StorageError as exc:
            logger.error(
                f"Не удалось удалить объект из S3 для документа {document_id}: {exc}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Не удалось удалить физический файл из хранилища. Запись в БД сохранена.",
            )

        await self.db.delete(doc)
        await self.db.commit()
