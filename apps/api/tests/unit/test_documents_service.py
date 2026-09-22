import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.enums import DocumentErrorCode, DocumentStatus
from app.models.phase2 import KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.services.knowledge.documents import KnowledgeService


def make_service(db: Any = None) -> Any:
    service = KnowledgeService.__new__(KnowledgeService)
    service.db = db if db is not None else AsyncMock()
    service.storage_client = MagicMock()
    service.max_file_size = 10 * 1024 * 1024
    service.allowed_extensions = {".pdf", ".txt", ".docx"}
    return service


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


class TestRetryDocument:
    @patch(
        "app.services.knowledge.documents.record_task_enqueued", new_callable=AsyncMock
    )
    def test_retry_failed_document_resumes_from_failed_stage(
        self, mock_record_enqueued
    ):
        mock_stage_tasks = {
            DocumentStatus.UPLOADED: MagicMock(name="parse_task"),
            DocumentStatus.PARSED: MagicMock(name="chunk_task"),
            DocumentStatus.CHUNKED: MagicMock(name="embed_task"),
            DocumentStatus.EMBEDDING: MagicMock(name="index_task"),
            DocumentStatus.EMBEDDED: MagicMock(name="index_task"),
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

            expected_task = mock_stage_tasks[expected_status]
            expected_task.delay.assert_called_once_with(
                document_id=str(doc.id),
                customer_id=str(doc.customer_id),
            )
            for status, task in mock_stage_tasks.items():
                if status != expected_status:
                    task.delay.assert_not_called()

            mock_record_enqueued.assert_awaited()
            assert result is doc

            mock_record_enqueued.reset_mock()
            for task in mock_stage_tasks.values():
                task.reset_mock()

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
