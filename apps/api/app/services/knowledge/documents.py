import logging
import os
from collections.abc import Sequence
from typing import Optional
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DocumentErrorCode, DocumentStatus, TaskType
from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.integrations.storage.paths import StorageCategory, build_object_key
from app.models.phase2 import KnowledgeChunk, KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.services.knowledge.pipeline import has_extracted_content
from app.tasks.document_blocks import deserialize_extracted_document
from app.tasks.outbox import (
    STAGE_TASK_CHUNK,
    STAGE_TASK_EMBED,
    STAGE_TASK_INDEX,
    STAGE_TASK_PARSE,
    clear_pending_outbox,
    dispatch_entries,
    enqueue_stage,
)

logger = logging.getLogger(__name__)

# Предел размера текста, который отдаётся в админку за один запрос.
CONTENT_PREVIEW_DEFAULT_CHARS = 50_000
CONTENT_PREVIEW_MAX_CHARS = 200_000

IN_FLIGHT_STATUSES = {
    DocumentStatus.UPLOADED,
    DocumentStatus.PARSING,
    DocumentStatus.PARSED,
    DocumentStatus.CHUNKING,
    DocumentStatus.CHUNKED,
    DocumentStatus.EMBEDDING,
    DocumentStatus.EMBEDDED,
    DocumentStatus.INDEXING,
}

_CODE_TO_STATUS = {
    DocumentErrorCode.PARSE_ERROR: DocumentStatus.UPLOADED,
    DocumentErrorCode.CHUNK_ERROR: DocumentStatus.PARSED,
    DocumentErrorCode.EMBEDDING_FAILED: DocumentStatus.CHUNKED,
    DocumentErrorCode.INDEX_ERROR: DocumentStatus.EMBEDDED,
}

# Статус документа -> имя Celery-задачи следующей стадии. Имена, а не объекты
# задач: запись создаётся в outbox, а публикует её dispatcher (app/tasks/outbox.py).
_PIPELINE_STAGE_TASK = {
    DocumentStatus.UPLOADED: STAGE_TASK_PARSE,
    DocumentStatus.PARSED: STAGE_TASK_CHUNK,
    DocumentStatus.CHUNKED: STAGE_TASK_EMBED,
    DocumentStatus.EMBEDDING: STAGE_TASK_EMBED,
    DocumentStatus.EMBEDDED: STAGE_TASK_INDEX,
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
            outbox_entry_id = await self._enqueue_pipeline_stage(doc)
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:  # noqa: BLE001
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

        # Публикуем сразу; если брокер недоступен, запись outbox дождётся
        # ближайшего тика beat и документ не зависнет в статусе uploaded.
        await dispatch_entries(self.db, [outbox_entry_id])

        return doc

    async def _enqueue_pipeline_stage(self, doc: KnowledgeDocument) -> UUID:
        """Записать в outbox следующую стадию пайплайна (без commit).

        Вызывающий обязан закоммитить это в одной транзакции со сменой статуса
        документа — только так гарантируется доставка следующей задачи.
        """
        return await enqueue_stage(
            self.db,
            document_id=doc.id,
            customer_id=doc.customer_id,
            task_name=_PIPELINE_STAGE_TASK[DocumentStatus(doc.status)],
            payload={"document_id": str(doc.id), "customer_id": str(doc.customer_id)},
        )

    async def get_documents(
        self,
        customer_id: UUID,
        skip: int = 0,
        limit: Optional[int] = None,
    ) -> Sequence[KnowledgeDocument]:
        stmt = (
            select(KnowledgeDocument).where(
                KnowledgeDocument.customer_id == customer_id
            )
            # Стабильный порядок: список перезапрашивается по мере обработки,
            # строки не должны «прыгать» между ответами.
            .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id)
        )
        if skip:
            stmt = stmt.offset(skip)
        if limit is not None:
            stmt = stmt.limit(limit)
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

        if doc.status in IN_FLIGHT_STATUSES:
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

        # Неизвестный/не привязанный к стадии код -> безопасный перезапуск
        # с начала, а не 500 на KeyError.
        doc.status = DocumentStatus.UPLOADED
        if doc.error_code:
            try:
                doc.status = _CODE_TO_STATUS[DocumentErrorCode(doc.error_code)]
            except (ValueError, KeyError):
                pass

        if doc.error_code in (
            DocumentErrorCode.PARSE_ERROR,
            DocumentErrorCode.CHUNK_ERROR,
        ):
            doc.chunk_count = 0
            doc.embedded_chunk_count = 0

        doc.error_code = None
        doc.error_message = None
        # Документ снова в работе: предыдущая попытка завершена, её finished_at
        # больше не относится к текущему прогону. started_at не сбрасывается —
        # отсчёт ведётся с начала первой попытки.
        doc.finished_at = None

        try:
            # Неотправленная запись (например, документ признан failed
            # reconcile'ом до того, как dispatcher его опубликовал) больше не
            # актуальна — пайплайн перезапускается с предыдущей стадии.
            await clear_pending_outbox(self.db, document_id=doc.id)
            outbox_entry_id = await self._enqueue_pipeline_stage(doc)
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:  # noqa: BLE001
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

        # Публикуем сразу; при недоступном брокере запись дождётся beat-тика.
        await dispatch_entries(self.db, [outbox_entry_id])

        return doc

    async def _get_document_for_update(
        self, customer_id: UUID, document_id: UUID
    ) -> KnowledgeDocument:
        """Документ с блокировкой строки: защита от двойного клика по действию."""
        stmt = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.customer_id == customer_id,
                KnowledgeDocument.id == document_id,
            )
            .with_for_update()
        )
        doc = (await self.db.execute(stmt)).scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Документ не найден или у вас нет к нему доступа.",
            )
        return doc

    async def reparse_document(
        self, customer_id: UUID, document_id: UUID
    ) -> KnowledgeDocument:
        """Повторить парсинг и всю обработку: парсинг -> чанкинг -> векторизация -> индекс.

        Допустима для ``ready`` и ``failed``. Чанки действующей версии НЕ
        удаляются: документ остаётся в поиске, пока индексация не
        переключит ``active_document_version``. Если текст и версии алгоритмов
        не изменились, чанкинг/векторизация пропускаются (``content_hash``),
        иначе строится новая версия чанков (blue/green) и старая
        удаляется только после успешной индексации.
        """
        doc = await self._get_document_for_update(customer_id, document_id)

        if DocumentStatus(doc.status) not in {
            DocumentStatus.READY,
            DocumentStatus.FAILED,
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Document is in '{doc.status}' status. "
                    "Only 'ready' or 'failed' documents can be reparsed."
                ),
            )

        try:
            await clear_pending_outbox(self.db, document_id=doc.id)
            doc.status = DocumentStatus.UPLOADED
            doc.progress = 0
            # chunk_count не трогаем: он описывает действующую версию и нужен,
            # если чанкинг будет пропущен как неизменившийся.
            doc.embedded_chunk_count = 0
            doc.error_code = None
            doc.error_message = None
            doc.started_at = None
            doc.finished_at = None
            # parsed_at сбрасывается, чтобы артефакт прошлого прогона
            # не показывался как «извлечённое содержимое» до нового парсинга.
            doc.parsed_at = None
            outbox_entry_id = await self._enqueue_pipeline_stage(doc)
            await self.db.commit()
            await self.db.refresh(doc)
        except Exception as db_exc:  # noqa: BLE001
            await self.db.rollback()
            logger.error(
                "DB commit failed during reparse reset for document %s: %s",
                document_id,
                db_exc,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error resetting document for reparse.",
            )

        await dispatch_entries(self.db, [outbox_entry_id])
        return doc

    async def revectorize_document(
        self, customer_id: UUID, document_id: UUID
    ) -> KnowledgeDocument:
        """Пересчитать эмбеддинги по существующим чанкам (парсинг не повторяется).

        Допустима для ``ready`` и ``failed`` при ``chunk_count > 0``.

        Если у документа есть действующая версия (``active_document_version``),
        её чанки копируются в новую версию без векторов, и стадия embedding
        заполняет именно её (blue/green): старая версия остаётся в поиске, а при
        сбое — остаётся действующей. Если действующей версии нет (первая
        обработка упала), векторы текущей версии обнуляются на месте.
        """
        doc = await self._get_document_for_update(customer_id, document_id)

        if DocumentStatus(doc.status) not in {
            DocumentStatus.READY,
            DocumentStatus.FAILED,
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Document is in '{doc.status}' status. "
                    "Only 'ready' or 'failed' documents can be revectorized."
                ),
            )
        if doc.chunk_count <= 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "У документа нет фрагментов для векторизации. "
                    "Используйте Retry или Reparse."
                ),
            )

        try:
            await clear_pending_outbox(self.db, document_id=doc.id)
            chunk_total = await self._reset_chunks_for_revectorize(doc)
            doc.chunk_count = chunk_total
            doc.status = DocumentStatus.CHUNKED
            doc.progress = 50
            doc.embedded_chunk_count = 0
            doc.error_code = None
            doc.error_message = None
            doc.finished_at = None
            outbox_entry_id = await self._enqueue_pipeline_stage(doc)
            await self.db.commit()
            await self.db.refresh(doc)
        except HTTPException:
            await self.db.rollback()
            raise
        except Exception as db_exc:  # noqa: BLE001
            await self.db.rollback()
            logger.error(
                "DB commit failed during revectorize reset for document %s: %s",
                document_id,
                db_exc,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error resetting document for revectorization.",
            )

        await dispatch_entries(self.db, [outbox_entry_id])
        return doc

    async def _reset_chunks_for_revectorize(self, doc: KnowledgeDocument) -> int:
        """Подготовить чанки к пересчёту векторов; вернуть их число.

        Меняет ``doc.document_version`` при blue/green-варианте. Стадия embedding
        работает с чанками ``doc.document_version`` и сама пропускается, если
        ``active_document_version == document_version`` и версии совпали, — поэтому
        новая версия (отличная от действующей) обязательна.
        """
        active = doc.active_document_version
        scope = (
            KnowledgeChunk.customer_id == doc.customer_id,
            KnowledgeChunk.document_id == doc.id,
        )

        if active is None:
            # Нечего сохранять в поиске: сбрасываем векторы текущей версии.
            version = doc.document_version or 1
            await self.db.execute(
                update(KnowledgeChunk)
                .where(*scope, KnowledgeChunk.document_version == version)
                .values(embedding=None, embedding_version=None)
            )
            count = await self.db.scalar(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(*scope, KnowledgeChunk.document_version == version)
            )
            return int(count or 0)

        target = active + 1
        source = (
            await self.db.execute(
                select(
                    KnowledgeChunk.chunk_index,
                    KnowledgeChunk.content,
                    KnowledgeChunk.page,
                    KnowledgeChunk.section,
                    KnowledgeChunk.heading,
                    KnowledgeChunk.source,
                    KnowledgeChunk.token_count,
                )
                .where(*scope, KnowledgeChunk.document_version == active)
                .order_by(KnowledgeChunk.chunk_index)
            )
        ).all()
        if not source:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Не найдены фрагменты действующей версии документа. "
                    "Используйте Reparse."
                ),
            )

        # Остатки прошлой неудачной попытки построить эту же версию.
        await self.db.execute(
            delete(KnowledgeChunk).where(
                *scope, KnowledgeChunk.document_version == target
            )
        )
        for (
            chunk_index,
            content,
            page,
            section,
            heading,
            source_value,
            token_count,
        ) in source:
            self.db.add(
                KnowledgeChunk(
                    customer_id=doc.customer_id,
                    document_id=doc.id,
                    chunk_index=chunk_index,
                    content=content,
                    embedding=None,
                    embedding_version=None,
                    document_version=target,
                    page=page,
                    section=section,
                    heading=heading,
                    source=source_value,
                    token_count=token_count,
                )
            )
        doc.document_version = target
        return len(source)

    async def get_extracted_content(
        self,
        customer_id: UUID,
        document_id: UUID,
        max_chars: int = CONTENT_PREVIEW_DEFAULT_CHARS,
    ) -> tuple[str, bool]:
        """Извлечённый текст документа (обрезанный до ``max_chars``).

        Возвращает ``(text, truncated)``. Tenant-изоляция — через
        ``get_document_by_id``; путь артефакта наружу не отдаётся.
        """
        max_chars = max(1, min(max_chars, CONTENT_PREVIEW_MAX_CHARS))
        doc = await self.get_document_by_id(customer_id, document_id)

        if not has_extracted_content(
            doc.status,
            has_artifact=bool(doc.parsed_artifact_path),
            has_parsed_at=doc.parsed_at is not None,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Извлечённое содержимое ещё не готово.",
            )

        try:
            data = await run_in_threadpool(
                self.storage_client.get_bytes, key=doc.parsed_artifact_path
            )
        except ObjectNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Извлечённое содержимое не найдено в хранилище.",
            )
        except StorageError as exc:
            logger.error(
                "Не удалось прочитать артефакт документа %s: %s", document_id, exc
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Внутренняя ошибка хранилища при чтении содержимого.",
            )

        text = data.decode("utf-8", errors="replace")
        try:
            extracted = deserialize_extracted_document(text)
        except ValueError:
            logger.warning(
                "Повреждённый parsed-артефакт документа %s, показываем как текст",
                document_id,
            )
            extracted = None
        if extracted is not None:
            text = extracted.to_text()
        return text[:max_chars], len(text) > max_chars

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
