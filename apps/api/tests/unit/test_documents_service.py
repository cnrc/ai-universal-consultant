import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.enums import DocumentErrorCode, DocumentStatus
from app.models.phase2 import KnowledgeDocument, PipelineOutbox
from app.models.tasks import BackgroundTask
from app.services.knowledge.documents import KnowledgeService
from app.tasks.outbox import (
    STAGE_TASK_CHUNK,
    STAGE_TASK_EMBED,
    STAGE_TASK_INDEX,
    STAGE_TASK_PARSE,
)


def make_service(db: Any = None) -> Any:
    service = KnowledgeService.__new__(KnowledgeService)
    service.db = db if db is not None else AsyncMock()
    service.storage_client = MagicMock()
    service.max_file_size = 10 * 1024 * 1024
    service.allowed_extensions = {".pdf", ".txt", ".docx"}
    return service


def outbox_entries(db: Any) -> list:
    """Записи PipelineOutbox, добавленные сервисом в этой сессии."""
    return [
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], PipelineOutbox)
    ]


def make_doc(status: str = "failed", *, cust_id=None) -> MagicMock:
    doc = MagicMock(spec=KnowledgeDocument)
    doc.id = uuid4()
    doc.customer_id = cust_id or uuid4()
    doc.status = status
    doc.progress = 50
    doc.chunk_count = 10
    doc.embedded_chunk_count = 5
    doc.error_code = "embedding_failed"
    doc.error_message = "provider timeout"
    doc.started_at = None
    doc.finished_at = None
    doc.parsed_at = None
    doc.file_path = f"customers/{doc.customer_id}/knowledge/{doc.id}/doc.pdf"
    return doc


def _mock_find_document_result(doc) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = doc
    return result


def make_upload_file(name: str = "doc.txt") -> MagicMock:
    file = MagicMock()
    file.filename = name
    file.content_type = "text/plain"
    file.read = AsyncMock(side_effect=[b"file content", b""])
    return file


class TestUploadDocument:
    def test_enqueues_first_stage_in_same_transaction_as_document(self):
        """Первая стадия обязана попасть в outbox вместе с коммитом документа.

        Иначе падение публикации оставляет документ в статусе 'uploaded'
        навсегда, а retry API работает только для 'failed'.
        """
        service = make_service()
        dup_result = MagicMock()
        dup_result.scalar_one_or_none.return_value = None
        service.db.execute = AsyncMock(return_value=dup_result)

        customer_id = uuid4()
        doc = asyncio.run(
            service.upload_document(customer_id=customer_id, file=make_upload_file())
        )

        assert doc.status == DocumentStatus.UPLOADED
        assert doc.id is not None

        entries = outbox_entries(service.db)
        assert len(entries) == 1
        entry = entries[0]
        assert entry.task_name == STAGE_TASK_PARSE
        assert entry.payload == {
            "document_id": str(doc.id),
            "customer_id": str(customer_id),
        }
        # Документ и outbox-запись зафиксированы одной транзакцией.
        service.db.commit.assert_awaited_once()

    def test_rollback_discards_outbox_entry_when_commit_fails(self):
        service = make_service()
        dup_result = MagicMock()
        dup_result.scalar_one_or_none.return_value = None
        service.db.execute = AsyncMock(return_value=dup_result)
        service.db.commit = AsyncMock(side_effect=RuntimeError("db down"))

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                service.upload_document(customer_id=uuid4(), file=make_upload_file())
            )

        assert exc_info.value.status_code == 500
        service.db.rollback.assert_awaited_once()
        # S3-объект удаляется, а запись outbox откатывается вместе с документом.
        service.storage_client.delete_object.assert_called_once()


class TestRetryDocument:
    def test_retry_failed_document_resumes_from_failed_stage(self):
        mock_stage_tasks = {
            DocumentStatus.UPLOADED: STAGE_TASK_PARSE,
            DocumentStatus.PARSED: STAGE_TASK_CHUNK,
            DocumentStatus.CHUNKED: STAGE_TASK_EMBED,
            DocumentStatus.EMBEDDING: STAGE_TASK_EMBED,
            DocumentStatus.EMBEDDED: STAGE_TASK_INDEX,
        }

        cases = [
            (DocumentErrorCode.PARSE_ERROR, DocumentStatus.UPLOADED, True),
            (DocumentErrorCode.CHUNK_ERROR, DocumentStatus.PARSED, True),
            (DocumentErrorCode.EMBEDDING_FAILED, DocumentStatus.CHUNKED, False),
            (DocumentErrorCode.INDEX_ERROR, DocumentStatus.EMBEDDED, False),
        ]

        for error_code, expected_status, reset_counts in cases:
            doc = make_doc(status=DocumentStatus.FAILED)
            doc.error_code = error_code
            service = make_service()
            service.db.execute = AsyncMock(return_value=_mock_find_document_result(doc))
            service.db.commit = AsyncMock()
            service.db.rollback = AsyncMock()
            service.db.refresh = AsyncMock()

            with patch(
                "app.services.knowledge.documents._PIPELINE_STAGE_TASK",
                mock_stage_tasks,
            ):
                result = asyncio.run(
                    service.retry_document(
                        customer_id=doc.customer_id, document_id=doc.id
                    )
                )

            assert doc.status == expected_status
            if reset_counts:
                assert doc.chunk_count == 0
                assert doc.embedded_chunk_count == 0
            else:
                assert doc.chunk_count == 10
                assert doc.embedded_chunk_count == 5
            assert doc.error_code is None
            assert doc.error_message is None
            service.db.commit.assert_awaited()

            entries = outbox_entries(service.db)
            assert len(entries) == 1
            assert entries[0].task_name == mock_stage_tasks[expected_status]
            assert entries[0].payload == {
                "document_id": str(doc.id),
                "customer_id": str(doc.customer_id),
            }
            assert result is doc

    def test_retry_maps_embedding_status_to_embed_stage(self):
        """Документ, застрявший в 'embedding', обязан продолжить эмбеддинг.

        Раньше статус маппился на index_document, что пропускало бы незавершённый
        эмбеддинг и роняло индексацию на проверке 'chunks without embeddings'.
        """
        doc = make_doc(status=DocumentStatus.FAILED)
        doc.error_code = DocumentErrorCode.EMBEDDING_FAILED
        service = make_service()
        service.db.execute = AsyncMock(return_value=_mock_find_document_result(doc))

        asyncio.run(
            service.retry_document(customer_id=doc.customer_id, document_id=doc.id)
        )

        assert outbox_entries(service.db)[0].task_name == STAGE_TASK_EMBED

    def test_retry_clears_stale_outbox_entry(self):
        """Неотправленная запись (документ признан failed) снимается перед reset.

        Иначе повторный retry упёрся бы в конфликт dedup_key.
        """
        doc = make_doc(status=DocumentStatus.FAILED)
        doc.error_code = DocumentErrorCode.PARSE_ERROR
        service = make_service()
        service.db.execute = AsyncMock(return_value=_mock_find_document_result(doc))

        asyncio.run(
            service.retry_document(customer_id=doc.customer_id, document_id=doc.id)
        )

        # execute вызывается и на поиск документа, и на удаление outbox-записей
        assert service.db.execute.await_count == 2
        delete_stmt = service.db.execute.await_args_list[1].args[0]
        assert delete_stmt.__class__.__name__ == "Delete"
        assert delete_stmt.table.name == "pipeline_outbox"
        assert doc.id in delete_stmt.compile().params.values()

    def test_retry_non_failed_document_raises_409(self):
        doc = make_doc(status=DocumentStatus.READY)
        service = make_service()
        service.db.execute = AsyncMock(return_value=_mock_find_document_result(doc))

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                service.retry_document(customer_id=doc.customer_id, document_id=doc.id)
            )

        assert exc_info.value.status_code == 409

    def test_retry_missing_document_raises_404(self):
        service = make_service()
        mock_find = MagicMock()
        mock_find.scalar_one_or_none.return_value = None
        service.db.execute = AsyncMock(return_value=mock_find)

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                service.retry_document(customer_id=uuid4(), document_id=uuid4())
            )

        assert exc_info.value.status_code == 404


class TestCancelInflightTasks:
    @patch("app.tasks.tenant_limit.force_release_tenant_slot", new_callable=AsyncMock)
    @patch("celery.current_app")
    def test_delete_during_processing_releases_tenant_slot(
        self, mock_celery_app, mock_release
    ):
        service = make_service()
        doc = make_doc(status=DocumentStatus.EMBEDDING)

        task = MagicMock(spec=BackgroundTask)
        task.id = "task-1"
        task.status = "processing"
        task.started_at = None
        task.customer_id = doc.customer_id

        mock_find = MagicMock()
        mock_find.scalars.return_value.all.return_value = [task]
        service.db.execute = AsyncMock(return_value=mock_find)
        service.db.flush = AsyncMock()

        asyncio.run(service._cancel_inflight_tasks(doc))

        assert task.status == "cancelled"
        mock_celery_app.control.revoke.assert_called_once_with("task-1", terminate=True)
        # force-release по owner_id (Celery id): снимает capacity только этой
        # задачи, идемпотентно рядом с finally живого worker'а
        mock_release.assert_awaited_once_with(
            customer_id=str(doc.customer_id), owner_id="task-1"
        )
