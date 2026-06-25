# app/services/knowledge.py
import os
from typing import Sequence
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.storage.exceptions import StorageError
from app.integrations.storage.paths import StorageCategory, build_object_key
from app.models.phase2 import KnowledgeDocument

ALLOWED_EXTENSIONS = {".txt", ".pdf", ".docx"}


class KnowledgeService:
    """Центральный оркестратор бизнес-процессов базы знаний (RAG)."""

    def __init__(self, db_session: AsyncSession, storage_client) -> None:
        self.db = db_session
        self.storage_client = storage_client

    async def upload_document(
        self, customer_id: UUID, file: UploadFile
    ) -> KnowledgeDocument:
        filename = file.filename or "unnamed_file"
        ext = os.path.splitext(filename)[1].lower()

        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Недопустимый формат файла. Разрешены: {', '.join(ALLOWED_EXTENSIONS)}",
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

        file_data = await file.read()

        try:
            await run_in_threadpool(
                self.storage_client.put_bytes,
                key=object_key,
                data=file_data,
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
        await self.db.commit()
        await self.db.refresh(doc)

        return doc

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

    async def delete_document(self, customer_id: UUID, document_id: UUID) -> None:
        doc = await self.get_document_by_id(customer_id, document_id)

        try:
            await run_in_threadpool(
                self.storage_client.delete_object, key=doc.file_path
            )
        except StorageError:
            pass

        await self.db.delete(doc)
        await self.db.commit()
