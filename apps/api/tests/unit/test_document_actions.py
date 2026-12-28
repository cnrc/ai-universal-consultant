"""Reparse / Revectorize / просмотр извлечённого содержимого."""

from datetime import UTC
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1.routers.knowledge.documents import KnowledgeDocumentResponse
from app.core.enums import DocumentStatus
from app.integrations.storage.exceptions import ObjectNotFoundError
from app.services.knowledge.documents import CONTENT_PREVIEW_MAX_CHARS
from app.tasks.outbox import STAGE_TASK_EMBED, STAGE_TASK_PARSE
from tests.unit.test_documents_service import (
    _mock_find_document_result,
    make_doc,
    make_service,
    outbox_entries,
)


def _service_for(doc):
    service = make_service()
    service.db.execute = AsyncMock(return_value=_mock_find_document_result(doc))
    service.db.commit = AsyncMock()
    service.db.rollback = AsyncMock()
    service.db.refresh = AsyncMock()
    return service


class TestReparse:
    @pytest.mark.parametrize("status", ["ready", "failed"])
    async def test_resets_to_uploaded_and_enqueues_parse(self, status):
        """Reparse не удаляет чанки: действующая версия остаётся в поиске."""
        doc = make_doc(status=status)
        doc.parsed_at = object()
        service = _service_for(doc)

        result = await service.reparse_document(doc.customer_id, doc.id)

        assert result is doc
        assert doc.status == DocumentStatus.UPLOADED
        assert doc.progress == 0
        # chunk_count описывает действующую версию и сохраняется: если текст
        # не изменился, чанкинг будет пропущен и счётчик останется верным.
        assert doc.chunk_count == 10 and doc.embedded_chunk_count == 0
        assert doc.error_code is None and doc.error_message is None
        assert doc.finished_at is None and doc.started_at is None
        assert doc.parsed_at is None
        entries = outbox_entries(service.db)
        assert [e.task_name for e in entries] == [STAGE_TASK_PARSE]
        service.db.commit.assert_awaited()

    @pytest.mark.parametrize("status", ["uploaded", "parsing", "embedding", "indexing"])
    async def test_in_flight_document_is_rejected(self, status):
        doc = make_doc(status=status)
        service = _service_for(doc)
        with pytest.raises(HTTPException) as exc:
            await service.reparse_document(doc.customer_id, doc.id)
        assert exc.value.status_code == 409
        service.db.commit.assert_not_awaited()

    async def test_missing_document_is_404(self):
        service = _service_for(None)
        with pytest.raises(HTTPException) as exc:
            await service.reparse_document(uuid4(), uuid4())
        assert exc.value.status_code == 404

    async def test_commit_failure_rolls_back_and_returns_500(self):
        doc = make_doc(status="ready")
        service = _service_for(doc)
        service.db.commit = AsyncMock(side_effect=RuntimeError("db down"))
        with pytest.raises(HTTPException) as exc:
            await service.reparse_document(doc.customer_id, doc.id)
        assert exc.value.status_code == 500
        service.db.rollback.assert_awaited()


class TestRevectorize:
    @pytest.mark.parametrize("status", ["ready", "failed"])
    async def test_resets_to_chunked_and_enqueues_embed_only(self, status):
        doc = make_doc(status=status)
        doc.chunk_count = 248
        doc.embedded_chunk_count = 248
        service = _service_for(doc)
        service._reset_chunks_for_revectorize = AsyncMock(return_value=248)

        await service.revectorize_document(doc.customer_id, doc.id)

        service._reset_chunks_for_revectorize.assert_awaited_once_with(doc)
        assert doc.status == DocumentStatus.CHUNKED
        assert doc.progress == 50
        assert doc.embedded_chunk_count == 0
        assert doc.chunk_count == 248  # парсинг не повторяется
        assert doc.error_code is None and doc.finished_at is None
        assert [e.task_name for e in outbox_entries(service.db)] == [STAGE_TASK_EMBED]

    async def test_requires_existing_chunks(self):
        doc = make_doc(status="failed")
        doc.chunk_count = 0
        service = _service_for(doc)
        with pytest.raises(HTTPException) as exc:
            await service.revectorize_document(doc.customer_id, doc.id)
        assert exc.value.status_code == 409
        service.db.commit.assert_not_awaited()

    async def test_in_flight_document_is_rejected(self):
        doc = make_doc(status="embedding")
        service = _service_for(doc)
        with pytest.raises(HTTPException) as exc:
            await service.revectorize_document(doc.customer_id, doc.id)
        assert exc.value.status_code == 409

    async def test_missing_active_chunks_rolls_back_with_409(self):
        doc = make_doc(status="ready")
        service = _service_for(doc)
        service._reset_chunks_for_revectorize = AsyncMock(
            side_effect=HTTPException(status_code=409, detail="нет чанков")
        )
        with pytest.raises(HTTPException) as exc:
            await service.revectorize_document(doc.customer_id, doc.id)
        assert exc.value.status_code == 409
        service.db.rollback.assert_awaited()
        service.db.commit.assert_not_awaited()


class TestResetChunksForRevectorize:
    """Версионирование чанков: blue/green при наличии действующей версии."""

    async def test_active_version_is_copied_into_new_version(self):
        doc = make_doc(status="ready")
        doc.active_document_version = 3
        doc.document_version = 3
        service = make_service()
        source = MagicMock()
        source.all.return_value = [
            (0, "alpha", 1, "Intro", "Intro", "https://example.com/doc", 2),
            (1, "beta", 2, "Part > Sub", "Sub", "doc.pdf", 3),
        ]
        service.db.execute = AsyncMock(side_effect=[source, MagicMock()])
        service.db.add = MagicMock()

        total = await service._reset_chunks_for_revectorize(doc)

        assert total == 2
        assert doc.document_version == 4  # действующая версия (3) не затронута
        assert doc.active_document_version == 3
        added = [c.args[0] for c in service.db.add.call_args_list]
        assert [
            (
                c.chunk_index,
                c.content,
                c.document_version,
                c.page,
                c.section,
                c.heading,
                c.source,
                c.token_count,
            )
            for c in added
        ] == [
            (0, "alpha", 4, 1, "Intro", "Intro", "https://example.com/doc", 2),
            (1, "beta", 4, 2, "Part > Sub", "Sub", "doc.pdf", 3),
        ]
        assert all(c.embedding is None and c.embedding_version is None for c in added)

    async def test_no_active_version_resets_vectors_in_place(self):
        doc = make_doc(status="failed")
        doc.active_document_version = None
        doc.document_version = 1
        service = make_service()
        service.db.execute = AsyncMock(return_value=MagicMock())
        service.db.scalar = AsyncMock(return_value=7)
        service.db.add = MagicMock()

        total = await service._reset_chunks_for_revectorize(doc)

        assert total == 7
        assert doc.document_version == 1
        service.db.add.assert_not_called()

    async def test_active_version_without_chunks_is_409(self):
        doc = make_doc(status="ready")
        doc.active_document_version = 2
        doc.document_version = 2
        service = make_service()
        empty = MagicMock()
        empty.all.return_value = []
        service.db.execute = AsyncMock(return_value=empty)
        with pytest.raises(HTTPException) as exc:
            await service._reset_chunks_for_revectorize(doc)
        assert exc.value.status_code == 409


class TestExtractedContent:
    def _ready_doc(self):
        doc = make_doc(status="ready")
        doc.parsed_artifact_path = "customers/x/knowledge/y/doc.pdf.parsed.txt"
        doc.parsed_at = object()
        return doc

    async def test_returns_text_and_truncation_flag(self):
        doc = self._ready_doc()
        service = _service_for(doc)
        service.storage_client.get_bytes = MagicMock(return_value="привет мир".encode())

        text, truncated = await service.get_extracted_content(
            doc.customer_id, doc.id, max_chars=6
        )

        assert (text, truncated) == ("привет", True)

    async def test_short_text_is_not_truncated(self):
        doc = self._ready_doc()
        service = _service_for(doc)
        service.storage_client.get_bytes = MagicMock(return_value=b"abc")
        assert await service.get_extracted_content(doc.customer_id, doc.id) == (
            "abc",
            False,
        )

    async def test_structured_artifact_preview_has_no_page_markers(self):
        from app.tasks.document_blocks import (
            ExtractedBlock,
            ExtractedDocument,
            serialize_extracted_document,
        )

        doc = self._ready_doc()
        service = _service_for(doc)
        artifact = serialize_extracted_document(
            ExtractedDocument(
                blocks=(
                    ExtractedBlock(kind="paragraph", text="Первая", page=1),
                    ExtractedBlock(kind="paragraph", text="Вторая", page=2),
                )
            )
        ).encode("utf-8")
        service.storage_client.get_bytes = MagicMock(return_value=artifact)

        text, truncated = await service.get_extracted_content(doc.customer_id, doc.id)

        assert (text, truncated) == ("Первая\n\nВторая", False)
        assert "\ue000PAGE:" not in text

    async def test_max_chars_is_capped(self):
        doc = self._ready_doc()
        service = _service_for(doc)
        big = "a" * (CONTENT_PREVIEW_MAX_CHARS + 10)
        service.storage_client.get_bytes = MagicMock(return_value=big.encode())
        text, truncated = await service.get_extracted_content(
            doc.customer_id, doc.id, max_chars=10**9
        )
        assert len(text) == CONTENT_PREVIEW_MAX_CHARS and truncated

    async def test_stale_artifact_after_reparse_is_not_shown(self):
        doc = self._ready_doc()
        doc.status = "parsing"
        doc.parsed_at = None
        service = _service_for(doc)
        with pytest.raises(HTTPException) as exc:
            await service.get_extracted_content(doc.customer_id, doc.id)
        assert exc.value.status_code == 409
        service.storage_client.get_bytes.assert_not_called()

    async def test_missing_object_is_404(self):
        doc = self._ready_doc()
        service = _service_for(doc)
        service.storage_client.get_bytes = MagicMock(
            side_effect=ObjectNotFoundError("k")
        )
        with pytest.raises(HTTPException) as exc:
            await service.get_extracted_content(doc.customer_id, doc.id)
        assert exc.value.status_code == 404

    async def test_other_tenant_gets_404(self):
        service = _service_for(None)  # выборка по customer_id ничего не нашла
        with pytest.raises(HTTPException) as exc:
            await service.get_extracted_content(uuid4(), uuid4())
        assert exc.value.status_code == 404


class TestResponseSchema:
    def _orm(self, **over):
        from datetime import datetime

        base = {
            "id": uuid4(),
            "customer_id": uuid4(),
            "file_name": "price.pdf",
            "file_path": "customers/x/knowledge/y/price.pdf",
            "source_url": None,
            "status": "failed",
            "progress": 50,
            "chunk_count": 248,
            "embedded_chunk_count": 173,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
            "started_at": None,
            "finished_at": None,
            "parsed_at": datetime.now(UTC),
            "error_code": "embedding_failed",
            "error_message": "HTTPSConnectionPool https://api.x.io/v1?key=SECRET: timeout",
            "parsed_artifact_path": "customers/x/knowledge/y/price.pdf.parsed.txt",
        }
        base.update(over)
        return MagicMock(**base)

    def test_error_is_sanitized_and_stage_actions_are_server_driven(self):
        resp = KnowledgeDocumentResponse.model_validate(self._orm())
        data = resp.model_dump(mode="json")

        assert "SECRET" not in data["error_message"]
        assert data["stage"] == "failed"
        assert data["failed_stage"] == "embedding"
        assert data["available_actions"] == [
            "retry",
            "reparse",
            "revectorize",
            "view_content",
            "delete",
        ]
        assert (data["embedded_chunk_count"], data["chunk_count"]) == (173, 248)

    def test_internal_artifact_path_is_not_exposed(self):
        data = KnowledgeDocumentResponse.model_validate(self._orm()).model_dump(
            mode="json"
        )
        assert "parsed_artifact_path" not in data

    def test_embedding_progress_percent_uses_chunks(self):
        data = KnowledgeDocumentResponse.model_validate(
            self._orm(status="embedding", error_code=None, error_message=None)
        ).model_dump(mode="json")
        assert data["progress_percent"] == 67 and data["stage"] == "embedding"
