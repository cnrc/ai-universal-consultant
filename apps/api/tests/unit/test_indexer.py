import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from celery.exceptions import MaxRetriesExceededError, Retry

from app.core.config import settings
from app.core.enums import DocumentStatus, TaskStage
from app.integrations.storage.paths import PARSED_ARTIFACT_SUFFIX
from app.models.phase2 import KnowledgeChunk, KnowledgeDocument, PipelineOutbox
from app.tasks.chunker import get_chunking_version
from app.tasks.extractor import get_parser_version
from app.tasks.indexer import (
    _compute_content_hash,
    _is_document_cancellable,
    _mark_parent_terminal_failure,
    _run_chunking,
    _run_embedding,
    _run_indexing,
    _run_parsing,
    chunk_document,
    embed_document,
    index_document,
    parse_document,
)
from app.tasks.outbox import STAGE_TASK_CHUNK, STAGE_TASK_EMBED, STAGE_TASK_INDEX


@pytest.fixture
def document_id() -> str:
    return str(uuid4())


@pytest.fixture
def customer_id() -> str:
    return str(uuid4())


def make_doc(doc_id: str, cust_id: str, status: str) -> MagicMock:
    doc = MagicMock(spec=KnowledgeDocument)
    doc.id = UUID(doc_id)
    doc.customer_id = UUID(cust_id)
    doc.status = status
    doc.file_path = f"customers/{cust_id}/knowledge/{doc_id}/test.txt"
    doc.file_name = "test.txt"
    doc.source_url = None
    doc.parsed_artifact_path = None
    doc.parser_version = None
    doc.chunk_count = 1
    doc.embedded_chunk_count = 0
    doc.progress = 0
    doc.started_at = None
    doc.finished_at = None
    doc.content_hash = None
    doc.embedding_provider = None
    doc.embedding_model = None
    doc.embedding_version = None
    doc.chunking_version = None
    doc.document_version = 1
    doc.active_document_version = None
    return doc


_UNSET = object()


class FakeSession:
    """AsyncMock-сессия с настраиваемыми ответами execute для чанков."""

    def __init__(self, doc, *, existing_chunks=None, unembedded=_UNSET):
        self.doc = doc
        self.existing_chunks = existing_chunks
        self.unembedded = unembedded
        self.added: list = []
        session = AsyncMock()
        session.get = AsyncMock(return_value=doc)
        session.add = MagicMock(side_effect=self._record_add)
        session.delete = AsyncMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()

        mock_result = MagicMock()
        if existing_chunks is not None:
            mock_result.scalars.return_value = existing_chunks
        if unembedded is not _UNSET:
            mock_result.scalar.return_value = unembedded
        session.execute = AsyncMock(return_value=mock_result)

        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        self.session = session
        self.mock_result = mock_result

    def _record_add(self, obj) -> None:
        self.added.append(obj)

    @property
    def outbox_entries(self) -> list:
        """Записи PipelineOutbox, добавленные стадией в этой же транзакции."""
        return [obj for obj in self.added if isinstance(obj, PipelineOutbox)]

    @property
    def added_chunks(self) -> list:
        return [obj for obj in self.added if isinstance(obj, KnowledgeChunk)]


def make_chunk(content: str) -> MagicMock:
    chunk = MagicMock(spec=KnowledgeChunk)
    chunk.content = content
    chunk.embedding = None
    return chunk


def _static_batches(vectors):
    """Адаптер-заглушка: отдаёт готовые векторы одним батчем."""

    async def _iter(texts, budget=None):
        yield [(i, vector) for i, vector in enumerate(vectors)]

    return _iter


def _build_session(doc, chunks):
    fake = FakeSession(doc)
    fake.mock_result.scalars.return_value.all.return_value = chunks
    fake.session.scalar = AsyncMock(return_value=0)
    return fake


def _noop_tenant_slot(*args, **kwargs):
    @asynccontextmanager
    async def _ctx(*args, **kwargs):
        yield

    return _ctx(*args, **kwargs)


class TestParsingTask:
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_success_transitions_to_parsed_and_triggers_chunking(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.UPLOADED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"raw file bytes"
        mock_get_storage.return_value = mock_storage

        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "extracted text"
        mock_get_extractor.return_value = mock_extractor

        asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        assert doc.status == DocumentStatus.PARSED
        assert doc.progress == 25
        assert doc.parsed_artifact_path == doc.file_path + PARSED_ARTIFACT_SUFFIX
        assert doc.parser_version == get_parser_version()
        assert doc.parsed_at is not None
        # PARSING + PARSED
        assert fake.session.commit.await_count == 2
        mock_extractor.extract.assert_called_once_with(b"raw file bytes")
        # Следующая стадия записана в outbox в той же транзакции, что и статус.
        assert len(fake.outbox_entries) == 1
        entry = fake.outbox_entries[0]
        assert entry.task_name == STAGE_TASK_CHUNK
        assert entry.payload == {
            "document_id": document_id,
            "customer_id": customer_id,
            "parent_task_id": "task-123",
        }

    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_skipped_when_document_not_in_expected_status(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        assert doc.status == DocumentStatus.PARSED
        mock_get_storage.assert_not_called()
        mock_get_extractor.assert_not_called()
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_failure_sets_failed_with_error_code(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.UPLOADED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.side_effect = RuntimeError("S3 unavailable")
        mock_get_storage.return_value = mock_storage

        with pytest.raises(RuntimeError, match="S3 unavailable"):
            asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        assert doc.status == DocumentStatus.PARSING
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_aborts_when_document_deleted_before_write(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.UPLOADED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = True

        asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        mock_get_storage.assert_not_called()
        assert fake.outbox_entries == []


class TestChunkingTask:
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_success_transitions_to_chunked_without_duplicates(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + PARSED_ARTIFACT_SUFFIX
        doc.parser_version = get_parser_version()
        old_chunk = make_chunk("old chunk")
        fake = FakeSession(doc, existing_chunks=[old_chunk])
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage
        from app.tasks.chunker import TextChunk

        mock_chunk_text.return_value = [
            TextChunk(
                content="chunk1",
                chunk_index=0,
                page=1,
                section="Intro",
                heading="Intro",
                token_count=1,
            ),
            TextChunk(
                content="chunk2",
                chunk_index=1,
                page=1,
                section="Intro",
                heading="Intro",
                token_count=1,
            ),
        ]

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        assert doc.status == DocumentStatus.CHUNKED
        assert doc.chunk_count == 2
        assert doc.progress == 50
        mock_storage.get_bytes.assert_called_once_with(doc.parsed_artifact_path)
        mock_storage.put_bytes.assert_not_called()
        fake.session.execute.assert_called()

        added = fake.added_chunks
        assert [c.chunk_index for c in added] == [0, 1]
        assert all(c.embedding is None for c in added)
        assert [c.content for c in added] == ["chunk1", "chunk2"]
        assert [c.page for c in added] == [1, 1]
        assert [c.section for c in added] == ["Intro", "Intro"]
        assert [c.source for c in added] == [doc.file_name, doc.file_name]
        assert [c.token_count for c in added] == [1, 1]

        # Следующая стадия записана в outbox в той же транзакции, что и статус.
        assert len(fake.outbox_entries) == 1
        entry = fake.outbox_entries[0]
        assert entry.task_name == STAGE_TASK_EMBED
        assert entry.payload == {
            "document_id": document_id,
            "customer_id": customer_id,
            "parent_task_id": "parent-1",
        }

    @pytest.mark.parametrize("stored_version", [None, "stale-parser-hash"])
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_reextracts_when_parser_version_mismatch(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        mock_chunk_text,
        stored_version,
        document_id,
        customer_id,
    ):
        """Issue #72: устаревший (или legacy NULL) artifact не переиспользуется —
        текст берётся из исходного файла, артефакт и parser_version обновляются."""
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + PARSED_ARTIFACT_SUFFIX
        doc.parser_version = stored_version
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"fresh raw bytes"
        mock_get_storage.return_value = mock_storage

        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "fresh extracted text"
        mock_get_extractor.return_value = mock_extractor

        mock_chunk_text.return_value = ["chunk1"]

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        # устаревший artifact НЕ читается — только исходной файл
        mock_storage.get_bytes.assert_called_once_with(doc.file_path)
        mock_extractor.extract.assert_called_once_with(b"fresh raw bytes")
        mock_storage.put_bytes.assert_called_once_with(
            key=doc.parsed_artifact_path,
            data=b"fresh extracted text",
            content_type="text/plain; charset=utf-8",
        )
        assert doc.parser_version == get_parser_version()
        assert mock_chunk_text.call_args.kwargs["text"] == "fresh extracted text"
        assert doc.status == DocumentStatus.CHUNKED
        assert len(fake.outbox_entries) == 1
        assert fake.outbox_entries[0].task_name == STAGE_TASK_EMBED

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_skipped_when_document_not_in_expected_status(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDING)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        mock_get_storage.assert_not_called()
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_failure_sets_failed_with_chunk_error(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage

        mock_chunk_text.side_effect = ValueError("bad chunk params")

        with pytest.raises(ValueError, match="bad chunk params"):
            asyncio.run(
                _run_chunking(document_id, customer_id, parent_task_id="parent-1")
            )

        assert doc.status == DocumentStatus.CHUNKING
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_aborts_when_document_deleted_before_write(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = True
        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"text content"
        mock_get_storage.return_value = mock_storage

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        fake.session.delete.assert_not_called()
        assert fake.outbox_entries == []


class TestEmbeddingTask:
    def _build_session(self, doc, chunks):
        return _build_session(doc, chunks)

    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_success_embeds_chunks_and_triggers_index(
        self,
        mock_session_local,
        mock_create_adapter,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.chunk_count = 2
        chunks = [make_chunk("chunk1"), make_chunk("chunk2")]
        fake = self._build_session(doc, chunks)
        session = fake.session
        mock_session_local.return_value = session

        vectors = [[0.1] * 1536, [0.2] * 1536]
        mock_adapter = MagicMock()
        mock_adapter.iter_embed_batches = _static_batches(vectors)
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_embedding(document_id, customer_id, parent_task_id="parent-1"))

        assert [c.embedding for c in chunks] == vectors
        assert doc.embedded_chunk_count == 2
        assert doc.progress == 75
        # EMBEDDING + batch + EMBEDDED
        assert session.commit.await_count == 3
        # Следующая стадия записана в outbox в той же транзакции, что и статус.
        assert len(fake.outbox_entries) == 1
        entry = fake.outbox_entries[0]
        assert entry.task_name == STAGE_TASK_INDEX
        assert entry.payload == {
            "document_id": document_id,
            "customer_id": customer_id,
            "parent_task_id": "parent-1",
        }

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_run_embedding_passes_background_request_budget(
        self,
        mock_create_adapter,
        mock_session_local,
        document_id,
        customer_id,
    ):
        from app.core.config import settings
        from app.core.request_context import TimeBudget

        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        chunks = [make_chunk("chunk1")]
        fake = self._build_session(doc, chunks)
        mock_session_local.return_value = fake.session

        mock_adapter = MagicMock()
        captured = {}

        async def fake_iter(texts, budget=None):
            captured["budget"] = budget
            yield [(0, [0.1] * 1536)]

        mock_adapter.iter_embed_batches = fake_iter
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(
            _run_embedding(document_id, customer_id, parent_task_id="test-parent-id")
        )

        passed_budget = captured.get("budget")
        assert isinstance(passed_budget, TimeBudget)
        assert passed_budget._budget == settings.BACKGROUND_REQUEST_BUDGET

    @pytest.mark.asyncio
    async def test_embedding_adapter_forwards_budget(self):
        from app.core.request_context import TimeBudget
        from app.tasks.embeddings import EmbeddingAdapterImpl

        adapter = EmbeddingAdapterImpl()
        budget = TimeBudget(300.0)

        with patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch, patch(
            "app.tasks.embeddings.embed_text", new_callable=AsyncMock
        ) as mock_embed:
            mock_batch.side_effect = lambda texts, budget=None: [
                [0.1, 0.2] for _ in texts
            ]
            mock_embed.return_value = [0.1, 0.2]

            res_list = await adapter.embed(["test1", "test2"], budget=budget)
            assert len(res_list) == 2
            for call in mock_batch.call_args_list:
                assert call.kwargs.get("budget") is budget

            res_one = await adapter.embed_one("test3", budget=budget)
            assert res_one == [0.1, 0.2]
            assert mock_embed.call_args.kwargs.get("budget") is budget

    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_fails_when_document_has_no_chunks(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.chunk_count = 0
        fake = self._build_session(doc, [])
        mock_session_local.return_value = fake.session

        with pytest.raises(ValueError, match="не содержит фрагментов"):
            asyncio.run(
                _run_embedding(document_id, customer_id, parent_task_id="parent-1")
            )

        assert fake.outbox_entries == []
        assert doc.status != DocumentStatus.EMBEDDED

    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_skipped_when_document_not_in_expected_status(
        self,
        mock_session_local,
        mock_create_adapter,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = self._build_session(doc, [])
        mock_session_local.return_value = fake.session

        asyncio.run(_run_embedding(document_id, customer_id, parent_task_id="parent-1"))

        mock_create_adapter.assert_not_called()
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_failure_sets_failed_with_embedding_error(
        self,
        mock_session_local,
        mock_create_adapter,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        chunks = [make_chunk("chunk1")]
        fake = self._build_session(doc, chunks)
        mock_session_local.return_value = fake.session

        mock_adapter = MagicMock()

        def failing_iter(texts, budget=None):
            class G:
                def __aiter__(self):
                    return self

                async def __anext__(self):
                    raise RuntimeError("provider timeout")

            return G()

        mock_adapter.iter_embed_batches = failing_iter
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="provider timeout"):
            asyncio.run(
                _run_embedding(document_id, customer_id, parent_task_id="parent-1")
            )

        assert doc.status == DocumentStatus.EMBEDDING
        assert fake.outbox_entries == []

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_aborts_when_document_deleted_before_write(
        self,
        mock_session_local,
        mock_create_adapter,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        chunks = [make_chunk("chunk1")]
        fake = self._build_session(doc, chunks)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = True

        mock_adapter = MagicMock()
        called = {"n": 0}

        def never_iter(texts, budget=None):
            called["n"] += 1

        mock_adapter.iter_embed_batches = never_iter
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_embedding(document_id, customer_id, parent_task_id="parent-1"))

        assert called["n"] == 0
        assert all(c.embedding is None for c in chunks)

    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embed_batches_commits_incrementally(
        self,
        mock_session_local,
        mock_create_adapter,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.chunk_count = 50
        chunks = [make_chunk(f"chunk{i}") for i in range(50)]
        fake = self._build_session(doc, chunks)
        mock_session_local.return_value = fake.session

        call_texts = []

        async def fake_iter(texts, budget=None):
            from app.tasks.embeddings import split_into_batches

            for provider_batch in split_into_batches(texts):
                call_texts.append(list(provider_batch))
                yield [
                    (texts.index(t), [float(i)] * 1536)
                    for i, t in enumerate(provider_batch)
                ]

        mock_adapter = MagicMock()
        mock_adapter.iter_embed_batches = fake_iter
        mock_create_adapter.return_value = mock_adapter

        with patch.object(settings, "EMBEDDING_BATCH_SIZE", 20):
            asyncio.run(
                _run_embedding(document_id, customer_id, parent_task_id="parent-1")
            )

        assert len(call_texts) == 3
        assert call_texts[0] == [f"chunk{i}" for i in range(20)]
        assert call_texts[1] == [f"chunk{i}" for i in range(20, 40)]
        assert call_texts[2] == [f"chunk{i}" for i in range(40, 50)]
        assert all(c.embedding is not None for c in chunks)
        assert doc.embedded_chunk_count == 50
        assert doc.progress == 75
        # EMBEDDING + 3 батча + EMBEDDED
        assert fake.session.commit.await_count == 5
        assert len(fake.outbox_entries) == 1
        assert fake.outbox_entries[0].task_name == STAGE_TASK_INDEX


class TestIndexingTask:
    @patch("app.tasks.indexer.SessionLocal")
    def test_index_success_transitions_to_ready(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDED)
        fake = FakeSession(doc, unembedded=None)
        mock_session_local.return_value = fake.session

        asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.status == DocumentStatus.READY
        assert doc.progress == 100
        assert doc.finished_at is not None
        assert doc.active_document_version == doc.document_version
        assert fake.session.commit.await_count == 3

    @patch("app.tasks.indexer.SessionLocal")
    def test_index_rejects_document_with_unembedded_chunks(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDED)
        fake = FakeSession(doc, unembedded=3)
        mock_session_local.return_value = fake.session

        with pytest.raises(RuntimeError, match="3 chunks without embeddings"):
            asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.status == DocumentStatus.INDEXING

    @patch("app.tasks.indexer.SessionLocal")
    def test_index_skipped_when_document_not_in_expected_status(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.READY)
        fake = FakeSession(doc, unembedded=None)
        mock_session_local.return_value = fake.session

        asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.status == DocumentStatus.READY
        fake.session.commit.assert_not_called()

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.SessionLocal")
    def test_index_aborts_when_document_deleted_before_finalize(
        self,
        mock_session_local,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDING)
        fake = FakeSession(doc, unembedded=None)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = True

        asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.status != DocumentStatus.READY
        fake.session.commit.assert_not_called()


class TestStageOutboxHandoff:
    """Переход между стадиями обязан быть crash-safe.

    Статус документа и запись outbox фиксируются одной транзакцией, а публикация
    выполняется уже после commit'а. Если publish не прошёл, запись outbox
    переживает и её доставляет dispatcher — следующая стадия не теряется.
    """

    @patch("app.tasks.indexer.dispatch_entries", new_callable=AsyncMock)
    @patch("app.tasks.indexer.enqueue_stage", new_callable=AsyncMock)
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_commits_new_status_together_with_outbox_entry(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        mock_enqueue,
        mock_dispatch,
        document_id,
        customer_id,
    ):
        events: list = []
        doc = make_doc(document_id, customer_id, DocumentStatus.UPLOADED)
        fake = FakeSession(doc)
        fake.session.commit = AsyncMock(side_effect=lambda: events.append("commit"))
        mock_session_local.return_value = fake.session

        entry_id = uuid4()

        async def _enqueue(*_args, **kwargs):
            events.append(("enqueue", kwargs["task_name"], doc.status))
            return entry_id

        async def _dispatch(_session, entry_ids):
            events.append(("dispatch", list(entry_ids), doc.status))

        mock_enqueue.side_effect = _enqueue
        mock_dispatch.side_effect = _dispatch

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"raw"
        mock_get_storage.return_value = mock_storage
        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "text"
        mock_get_extractor.return_value = mock_extractor

        asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        # PARSING -> commit, затем новый статус пишется в outbox ДО commit'а
        # (одна транзакция), и только потом выполняется публикация.
        assert events[0] == "commit"
        assert events[1] == ("enqueue", STAGE_TASK_CHUNK, DocumentStatus.PARSED)
        assert events[2] == "commit"
        assert events[3] == ("dispatch", [entry_id], DocumentStatus.PARSED)

    @patch("app.tasks.outbox.celery_app")
    @patch("app.tasks.indexer.enqueue_stage", new_callable=AsyncMock)
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_parse_succeeds_and_keeps_outbox_entry_when_broker_unavailable(
        self,
        mock_session_local,
        mock_get_storage,
        mock_get_extractor,
        mock_enqueue,
        mock_celery,
        document_id,
        customer_id,
    ):
        """Падение брокера не роняет стадию и не теряет следующую задачу.

        Раньше стадия падала после commit'а, а её ретрай видел уже завершённый
        статус и просто завершался — документ навсегда оставался в 'parsed'.
        """
        mock_celery.send_task.side_effect = ConnectionError("broker down")

        doc = make_doc(document_id, customer_id, DocumentStatus.UPLOADED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        entry = MagicMock(spec=PipelineOutbox)
        entry.id = uuid4()
        entry.customer_id = UUID(customer_id)
        entry.document_id = UUID(document_id)
        entry.task_name = STAGE_TASK_CHUNK
        entry.payload = {
            "document_id": document_id,
            "customer_id": customer_id,
            "parent_task_id": "task-123",
        }
        entry.attempts = 0
        entry.last_error = None
        fake.mock_result.scalars.return_value.all.return_value = [entry]

        mock_enqueue.return_value = entry.id

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"raw"
        mock_get_storage.return_value = mock_storage
        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "text"
        mock_get_extractor.return_value = mock_extractor

        asyncio.run(_run_parsing(document_id, customer_id, task_id="task-123"))

        # Стадия завершена, публикация attempted, но запись outbox сохранена.
        assert doc.status == DocumentStatus.PARSED
        mock_celery.send_task.assert_called_once_with(
            STAGE_TASK_CHUNK, kwargs=entry.payload
        )
        assert entry.attempts == 1
        assert "broker down" in entry.last_error
        fake.session.delete.assert_not_called()
        # PARSING + PARSED (+ commit неуспешной попытки публикации)
        assert fake.session.commit.await_count == 3


class TestCeleryTaskWrappers:
    @patch("app.tasks.indexer.tenant_slot")
    @patch("app.tasks.indexer._run_parsing")
    def test_parse_document_task_calls_run_parsing(
        self, mock_run_parsing, mock_tenant_slot, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_parsing.return_value = None

        result = parse_document(document_id, customer_id)

        mock_run_parsing.assert_called_once_with(
            document_id=document_id, customer_id=customer_id, task_id=ANY
        )
        assert f"Document {document_id} parsed successfully" in result

    @patch("app.tasks.indexer.tenant_slot")
    @patch("app.tasks.indexer._run_chunking")
    def test_chunk_document_task_calls_run_chunking(
        self, mock_run_chunking, mock_tenant_slot, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_chunking.return_value = None

        result = chunk_document(document_id, customer_id)

        mock_run_chunking.assert_called_once_with(
            document_id=document_id,
            customer_id=customer_id,
            parent_task_id=ANY,
            task_id=ANY,
        )
        assert f"Document {document_id} chunked successfully" in result

    @patch("app.tasks.indexer.tenant_slot")
    @patch("app.tasks.indexer._run_embedding")
    def test_embed_document_task_calls_run_embedding(
        self, mock_run_embedding, mock_tenant_slot, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_embedding.return_value = None

        result = embed_document(document_id, customer_id)

        mock_run_embedding.assert_called_once_with(
            document_id=document_id,
            customer_id=customer_id,
            parent_task_id=ANY,
            task_id=ANY,
        )
        assert f"Document {document_id} embedded successfully" in result

    @patch("app.tasks.indexer.tenant_slot")
    @patch("app.tasks.indexer._run_indexing")
    def test_index_document_task_calls_run_indexing(
        self, mock_run_indexing, mock_tenant_slot, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_indexing.return_value = None

        result = index_document(document_id, customer_id)

        mock_run_indexing.assert_called_once_with(
            document_id=document_id,
            customer_id=customer_id,
            task_id=ANY,
            child_task_id=ANY,
        )
        assert f"Document {document_id} ready" in result


class TestIsDocumentCancellable:
    def _session(self, doc):
        session = AsyncMock()
        session.get = AsyncMock(return_value=doc)
        session.refresh = AsyncMock()
        return session

    def test_returns_true_and_skips_refresh_when_document_deleted(
        self, document_id, customer_id
    ):
        session = self._session(None)

        result = asyncio.run(
            _is_document_cancellable(
                session,
                UUID(document_id),
                UUID(customer_id),
                (DocumentStatus.PARSING,),
            )
        )

        assert result is True
        session.get.assert_awaited_once_with(
            KnowledgeDocument, UUID(document_id), populate_existing=True
        )
        session.refresh.assert_not_called()

    def test_returns_true_when_customer_mismatch(self, document_id, customer_id):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSING)
        session = self._session(doc)

        result = asyncio.run(
            _is_document_cancellable(
                session,
                UUID(document_id),
                uuid4(),
                (DocumentStatus.PARSING,),
            )
        )

        assert result is True

    def test_returns_true_when_status_left_expected_pipeline(
        self, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.FAILED)
        session = self._session(doc)

        result = asyncio.run(
            _is_document_cancellable(
                session,
                UUID(document_id),
                UUID(customer_id),
                (DocumentStatus.PARSING,),
            )
        )

        assert result is True

    def test_returns_false_when_document_still_in_expected_status(
        self, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSING)
        session = self._session(doc)

        result = asyncio.run(
            _is_document_cancellable(
                session,
                UUID(document_id),
                UUID(customer_id),
                (DocumentStatus.PARSING,),
            )
        )

        assert result is False


class TestMarkParentTerminalFailure:
    """Терминальный сбой обязан закрывать пару started_at/finished_at.

    finished_at писался только на успехе (_run_indexing), поэтому документ в
    failed отдавал started_at с пустым finished_at и длительность прогона
    посчитать было нельзя.
    """

    @patch("app.tasks.indexer.SessionLocal")
    def test_terminal_failure_sets_failed_and_finished_at(
        self, mock_session_local, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDING.value)
        doc.error_code = None
        doc.error_message = None
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        asyncio.run(
            _mark_parent_terminal_failure(
                task_id="celery-root-1",
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.EMBED,
                message="Embedding not complete",
            )
        )

        assert doc.status == DocumentStatus.FAILED.value
        assert doc.error_message == "Embedding not complete"
        assert isinstance(doc.finished_at, datetime)
        fake.session.commit.assert_awaited_once()

    @patch("app.tasks.indexer.SessionLocal")
    def test_terminal_failure_keeps_finished_at_untouched_for_other_tenant(
        self, mock_session_local, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDING.value)
        doc.customer_id = uuid4()
        doc.error_code = None
        doc.error_message = None
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        asyncio.run(
            _mark_parent_terminal_failure(
                task_id="celery-root-1",
                customer_id=customer_id,
                document_id=document_id,
                stage=TaskStage.EMBED,
                message="Embedding not complete",
            )
        )

        assert doc.status == DocumentStatus.EMBEDDING.value
        assert doc.finished_at is None
        assert doc.error_message is None
        fake.session.commit.assert_awaited_once()


class TestRetryExhaustionTerminalFailure:
    """Terminal failure обязан выполняться при исчерпании Celery retries.

    Celery Task.retry(exc=exc) после лимита бросает исходное exc, а не
    MaxRetriesExceededError, поэтому старая ветка
    ``except self.MaxRetriesExceededError`` была недостижима и документ
    оставался в parsing/chunking/embedding/indexing вместо failed.
    """

    @patch("app.tasks.indexer._mark_parent_terminal_failure", new_callable=AsyncMock)
    @patch("app.tasks.indexer._run_parsing")
    @patch("app.tasks.indexer.tenant_slot")
    def test_parse_marks_terminal_failure_when_retries_exhausted(
        self, mock_tenant_slot, mock_run_parsing, mock_mark, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_parsing.side_effect = RuntimeError("S3 unavailable")

        task = parse_document._get_current_object()
        task.push_request(args=(document_id, customer_id), kwargs={}, retries=3)
        try:
            with pytest.raises(RuntimeError, match="S3 unavailable"):
                task.run(document_id, customer_id)
        finally:
            task.pop_request()

        mock_mark.assert_awaited_once_with(
            task_id=ANY,
            child_task_id=ANY,
            customer_id=customer_id,
            document_id=document_id,
            stage=TaskStage.PARSE,
            message="Parsing not complete: repetition limit exceeded",
        )

    @patch("app.tasks.indexer._mark_parent_terminal_failure", new_callable=AsyncMock)
    @patch("app.tasks.indexer._run_parsing")
    @patch("app.tasks.indexer.tenant_slot")
    def test_parse_schedules_retry_while_attempts_remain(
        self, mock_tenant_slot, mock_run_parsing, mock_mark, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_parsing.side_effect = RuntimeError("S3 unavailable")

        task = parse_document._get_current_object()
        with patch.object(task, "retry", side_effect=Retry("scheduled")) as mock_retry:
            task.push_request(args=(document_id, customer_id), kwargs={}, retries=0)
            try:
                with pytest.raises(Retry, match="scheduled"):
                    task.run(document_id, customer_id)
            finally:
                task.pop_request()

        mock_retry.assert_called_once()
        assert isinstance(mock_retry.call_args.kwargs["exc"], RuntimeError)
        mock_mark.assert_not_awaited()

    @patch("app.tasks.indexer._mark_parent_terminal_failure", new_callable=AsyncMock)
    @patch("app.tasks.indexer._run_indexing")
    @patch("app.tasks.indexer.tenant_slot")
    def test_index_marks_terminal_when_max_retries_exceeded_propagates(
        self, mock_tenant_slot, mock_run_indexing, mock_mark, document_id, customer_id
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_indexing.side_effect = MaxRetriesExceededError("exhausted")

        task = index_document._get_current_object()
        task.push_request(
            args=(document_id, customer_id, "parent-1"),
            kwargs={},
            retries=0,
            id="child-9",
        )
        try:
            with pytest.raises(MaxRetriesExceededError):
                task.run(document_id, customer_id, "parent-1")
        finally:
            task.pop_request()

        mock_mark.assert_awaited_once_with(
            task_id="parent-1",
            child_task_id="child-9",
            customer_id=customer_id,
            document_id=document_id,
            stage=TaskStage.INDEX,
            message="Indexing not complete: repetition limit exceeded",
        )

    @patch("app.tasks.indexer._mark_parent_terminal_failure", new_callable=AsyncMock)
    @patch("app.tasks.indexer.tenant_slot")
    def test_slot_wait_retry_propagates_without_extra_retry(
        self, mock_tenant_slot, mock_mark, document_id, customer_id
    ):
        """Retry из tenant_slot (ожидание слота) проходит насквозь:

        уже опубликованная Celery-реплика не должна порождать вторую —
        helper обязан пробросить Retry, не вызывая task.retry() снова.
        """
        mock_tenant_slot.side_effect = Retry("slot busy")

        task = parse_document._get_current_object()
        with patch.object(task, "retry") as mock_retry:
            task.push_request(args=(document_id, customer_id), kwargs={}, retries=0)
            try:
                with pytest.raises(Retry, match="slot busy"):
                    task.run(document_id, customer_id)
            finally:
                task.pop_request()

        mock_retry.assert_not_called()
        mock_mark.assert_not_awaited()


class TestChildTaskRowConsistency:
    """Child-строки BackgroundTask обязаны отражать собственный Celery id.

    Child создаётся parent'ом через record_task_enqueued(child.id) со статусом
    pending; без обновления собственной строки при выполнении stage и без
    финализации при успешном завершении она навсегда остаётся pending —
    это ломает мониторинг и cancellation.
    """

    @patch("app.tasks.indexer.TaskTracker")
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_chunk_tracking_updates_child_and_parent_rows(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        mock_tracker_cls,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = FakeSession(doc)
        mock_session_local.return_value = fake.session

        tracker = mock_tracker_cls.return_value
        tracker.ensure_created = AsyncMock()
        tracker.start = AsyncMock()
        tracker.progress = AsyncMock()

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage
        mock_chunk_text.return_value = ["chunk1"]

        asyncio.run(
            _run_chunking(
                document_id,
                customer_id,
                parent_task_id="root-1",
                task_id="child-1",
            )
        )

        kwargs = mock_tracker_cls.call_args.kwargs
        assert kwargs["task_id"] == "child-1"
        assert kwargs["mirror_ids"] == ("root-1",)

        tracker.ensure_created.assert_awaited_once()
        tracker.start.assert_awaited_once_with(TaskStage.CHUNK)
        tracker.progress.assert_awaited_once_with(percent=50, stage=TaskStage.CHUNK)

    @patch("app.tasks.indexer._complete_child_task_row", new_callable=AsyncMock)
    @patch("app.tasks.indexer._run_chunking")
    @patch("app.tasks.indexer.tenant_slot")
    def test_chunk_success_completes_own_child_row(
        self,
        mock_tenant_slot,
        mock_run_chunking,
        mock_complete_child,
        document_id,
        customer_id,
    ):
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_chunking.return_value = None

        task = chunk_document._get_current_object()
        task.push_request(args=(), kwargs={}, id="child-1")
        try:
            result = task.run(document_id, customer_id, parent_task_id="root-1")
        finally:
            task.pop_request()

        assert f"Document {document_id} chunked successfully" in result
        mock_complete_child.assert_awaited_once_with(
            "child-1", customer_id, document_id
        )

    @patch("app.tasks.indexer._complete_child_task_row", new_callable=AsyncMock)
    @patch("app.tasks.indexer._run_chunking")
    @patch("app.tasks.indexer.tenant_slot")
    def test_chunk_resume_root_row_not_completed_mid_pipeline(
        self,
        mock_tenant_slot,
        mock_run_chunking,
        mock_complete_child,
        document_id,
        customer_id,
    ):
        """Resume-пайплайн (без parent_task_id): child == aggregate root.

        Агрегатная строка не должна завершаться после chunk — она
        завершается только в конце index-стадии.
        """
        mock_tenant_slot.side_effect = _noop_tenant_slot
        mock_run_chunking.return_value = None

        task = chunk_document._get_current_object()
        task.push_request(args=(), kwargs={}, id="child-1")
        try:
            task.run(document_id, customer_id)
        finally:
            task.pop_request()

        mock_complete_child.assert_not_awaited()

    @patch("app.tasks.indexer._mark_parent_terminal_failure", new_callable=AsyncMock)
    @patch("app.tasks.indexer.tenant_slot")
    def test_chunk_slot_unavailable_fails_child_row(
        self,
        mock_tenant_slot,
        mock_mark,
        document_id,
        customer_id,
    ):
        from app.tasks.tenant_limit import TenantSlotUnavailableError

        mock_tenant_slot.side_effect = TenantSlotUnavailableError(
            customer_id=customer_id, attempts=40, countdown=15
        )

        task = chunk_document._get_current_object()
        task.push_request(args=(), kwargs={}, id="child-1")
        try:
            with pytest.raises(TenantSlotUnavailableError):
                task.run(document_id, customer_id, parent_task_id="root-1")
        finally:
            task.pop_request()

        mock_mark.assert_awaited_once_with(
            task_id="root-1",
            child_task_id="child-1",
            customer_id=customer_id,
            document_id=document_id,
            stage=TaskStage.CHUNK,
            code=ANY,
            message=ANY,
        )


class TestVersionedReindex:
    """Безопасная повторная индексация и изоляция версий."""

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_reindex_creates_new_version_and_keeps_active_version(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        doc.document_version = 1
        doc.active_document_version = 1
        active_chunk = make_chunk("old content")
        active_chunk.document_version = 1
        fake = FakeSession(doc, existing_chunks=[active_chunk])
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage
        mock_chunk_text.return_value = ["new1", "new2"]

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        assert doc.document_version == 2
        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.CHUNKED
        added = fake.added_chunks
        assert [c.chunk_index for c in added] == [0, 1]
        assert all(c.document_version == 2 for c in added)
        assert all(c.embedding is None for c in added)
        fake.session.delete.assert_not_called()

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_first_index_creates_version_one_and_activates_it(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        fake = FakeSession(doc, existing_chunks=[])
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage
        mock_chunk_text.return_value = ["chunk1"]

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        assert doc.document_version == 1
        assert doc.active_document_version is None
        added = fake.added_chunks
        assert [c.document_version for c in added] == [1]

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_failed_embedding_keeps_previous_active_version(
        self,
        mock_session_local,
        mock_create_adapter,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.document_version = 2
        doc.active_document_version = 1
        chunks = [make_chunk("c1"), make_chunk("c2")]
        for c in chunks:
            c.document_version = 2
        fake = _build_session(doc, chunks)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = False

        def failing_iter(texts, budget=None):
            class G:
                def __aiter__(self):
                    return self

                async def __anext__(self):
                    raise RuntimeError("provider down")

            return G()

        mock_adapter = MagicMock()
        mock_adapter.iter_embed_batches = failing_iter
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(RuntimeError, match="provider down"):
            asyncio.run(
                _run_embedding(document_id, customer_id, parent_task_id="parent-1")
            )

        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.EMBEDDING
        assert all(c.embedding is None for c in chunks)

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_partial_batch_failure_keeps_already_committed_embeddings(
        self,
        mock_session_local,
        mock_create_adapter,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.document_version = 1
        doc.active_document_version = 1
        chunks = [make_chunk(f"c{i}") for i in range(4)]
        for c in chunks:
            c.document_version = 1
        fake = _build_session(doc, chunks)
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = False

        async def flaky_iter(texts, budget=None):
            yield [(0, [0.1] * 1536), (1, [0.2] * 1536)]
            raise RuntimeError("batch 2 failed")

        mock_adapter = MagicMock()
        mock_adapter.iter_embed_batches = flaky_iter
        mock_create_adapter.return_value = mock_adapter

        with (
            patch.object(settings, "EMBEDDING_BATCH_SIZE", 2),
            pytest.raises(RuntimeError, match="batch 2 failed"),
        ):
            asyncio.run(
                _run_embedding(document_id, customer_id, parent_task_id="parent-1")
            )

        assert chunks[0].embedding == [0.1] * 1536
        assert chunks[1].embedding == [0.2] * 1536
        assert chunks[2].embedding is None
        assert chunks[3].embedding is None
        assert fake.session.commit.await_count == 2

    @patch("app.tasks.indexer._is_document_cancellable", new_callable=AsyncMock)
    @patch("app.tasks.indexer.create_embedding_adapter")
    @patch("app.tasks.indexer.SessionLocal")
    def test_embedding_skipped_when_content_and_versions_match(
        self,
        mock_session_local,
        mock_create_adapter,
        mock_is_cancellable,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.CHUNKED)
        doc.document_version = 1
        doc.active_document_version = 1
        doc.content_hash = "abc123"
        doc.embedding_provider = settings.EMBEDDING_PROVIDER
        doc.embedding_model = settings.EMBEDDING_MODEL
        doc.embedding_version = settings.EMBEDDING_VERSION
        doc.chunking_version = get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        )
        fake = _build_session(doc, [])
        mock_session_local.return_value = fake.session
        mock_is_cancellable.return_value = False

        mock_adapter = MagicMock()
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_embedding(document_id, customer_id, parent_task_id="parent-1"))

        mock_create_adapter.assert_not_called()
        assert doc.status == DocumentStatus.EMBEDDED
        assert len(fake.outbox_entries) == 1
        assert fake.outbox_entries[0].task_name == STAGE_TASK_INDEX

    @patch("app.tasks.indexer.SessionLocal")
    def test_index_switches_active_version_to_new(
        self, mock_session_local, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDED)
        doc.document_version = 2
        doc.active_document_version = 1
        fake = FakeSession(doc, unembedded=0)
        mock_session_local.return_value = fake.session

        asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.active_document_version == 2
        assert doc.status == DocumentStatus.READY

    @patch("app.tasks.indexer.SessionLocal")
    def test_index_fails_when_new_version_has_unembedded_chunks(
        self, mock_session_local, document_id, customer_id
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDED)
        doc.document_version = 2
        doc.active_document_version = 1
        fake = FakeSession(doc, unembedded=4)
        mock_session_local.return_value = fake.session

        with pytest.raises(RuntimeError, match="4 chunks without embeddings"):
            asyncio.run(_run_indexing(document_id, customer_id, task_id="task-1"))

        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.INDEXING

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_identical_content_reindex_keeps_version(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        doc.document_version = 1
        doc.active_document_version = 1
        doc.parsed_artifact_path = doc.file_path + PARSED_ARTIFACT_SUFFIX
        doc.parser_version = get_parser_version()
        doc.content_hash = _compute_content_hash("parsed artifact text")
        doc.embedding_provider = settings.EMBEDDING_PROVIDER
        doc.embedding_model = settings.EMBEDDING_MODEL
        doc.embedding_version = settings.EMBEDDING_VERSION
        doc.chunking_version = get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        )
        active_chunk = make_chunk("old content")
        active_chunk.document_version = 1
        fake = FakeSession(doc, existing_chunks=[active_chunk])
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        assert doc.document_version == 1
        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.CHUNKED
        assert doc.progress == 50
        assert fake.added_chunks == []
        mock_chunk_text.assert_not_called()
        assert len(fake.outbox_entries) == 1
        assert fake.outbox_entries[0].task_name == STAGE_TASK_EMBED

    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.SessionLocal")
    def test_changed_content_reindex_creates_new_version(
        self,
        mock_session_local,
        mock_get_storage,
        mock_chunk_text,
        document_id,
        customer_id,
    ):
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSED)
        doc.document_version = 1
        doc.active_document_version = 1
        doc.parsed_artifact_path = doc.file_path + PARSED_ARTIFACT_SUFFIX
        doc.parser_version = get_parser_version()
        doc.content_hash = "stale-hash-of-old-content"
        doc.embedding_provider = settings.EMBEDDING_PROVIDER
        doc.embedding_model = settings.EMBEDDING_MODEL
        doc.embedding_version = settings.EMBEDDING_VERSION
        doc.chunking_version = get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        )
        active_chunk = make_chunk("old content")
        active_chunk.document_version = 1
        fake = FakeSession(doc, existing_chunks=[active_chunk])
        mock_session_local.return_value = fake.session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"parsed artifact text"
        mock_get_storage.return_value = mock_storage
        mock_chunk_text.return_value = ["new1", "new2"]

        asyncio.run(_run_chunking(document_id, customer_id, parent_task_id="parent-1"))

        assert doc.document_version == 2
        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.CHUNKED
        assert doc.content_hash == _compute_content_hash("parsed artifact text")
        added = fake.added_chunks
        assert [c.document_version for c in added] == [2, 2]
