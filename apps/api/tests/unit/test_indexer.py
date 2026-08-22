import asyncio
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.tasks.indexer import (
    _run_embedding,
    _run_indexing,
    embed_document_chunk,
    index_knowledge_document,
)


@pytest.fixture
def document_id() -> str:
    return str(uuid4())


@pytest.fixture
def customer_id() -> str:
    return str(uuid4())


def make_mock_session(doc):
    session = AsyncMock()
    session.get = AsyncMock(return_value=doc)
    session.add = MagicMock()
    session.delete = AsyncMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value = []
    session.execute = AsyncMock(return_value=mock_result)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


def make_mock_doc(doc_id: str, cust_id: str, status: str = "pending"):
    doc_uuid = UUID(doc_id)
    cust_uuid = UUID(cust_id)
    doc = MagicMock(spec=KnowledgeDocument)
    doc.id = doc_uuid
    doc.customer_id = cust_uuid
    doc.status = status
    doc.file_path = f"customers/{cust_uuid}/knowledge/{doc_uuid}/test.txt"
    doc.file_name = "test.txt"
    return doc


class TestIndexerStatusHandling:
    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.embed_document_chunk")
    def test_success_sets_status_processing_and_triggers_embedding(
        self,
        mock_embed_task,
        mock_chunk_text,
        mock_get_extractor,
        mock_get_storage,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id)
        session = make_mock_session(doc)
        mock_session_local.return_value = session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"test content"
        mock_get_storage.return_value = mock_storage

        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "test content"
        mock_get_extractor.return_value = mock_extractor

        mock_chunk_text.return_value = ["chunk1", "chunk2"]

        asyncio.run(_run_indexing(document_id, customer_id, task_id="test-task-id"))

        assert doc.status == "processing"
        session.commit.assert_called_once()
        mock_embed_task.delay.assert_called_once_with(
            document_id=document_id,
            customer_id=customer_id,
            parent_task_id="test-task-id",
        )

        added_chunks = [call.args[0] for call in session.add.call_args_list]
        assert [c.chunk_index for c in added_chunks] == [0, 1]
        assert all(c.embedding is None for c in added_chunks)

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.get_storage_client")
    def test_error_sets_status_error(
        self,
        mock_get_storage,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id)

        session = AsyncMock()
        session.get = AsyncMock(side_effect=[doc, doc])
        session.add = MagicMock()
        session.delete = AsyncMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value = []
        session.execute = AsyncMock(return_value=mock_result)
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_local.return_value = session

        mock_storage = MagicMock()
        mock_storage.get_bytes.side_effect = Exception("S3 error")
        mock_get_storage.return_value = mock_storage

        with pytest.raises(Exception, match="S3 error"):
            asyncio.run(_run_indexing(document_id, customer_id, task_id="test-task-id"))

        assert doc.status == "failed"
        assert session.rollback.call_count >= 1
        session.commit.assert_called()

    @patch("app.tasks.indexer.SessionLocal")
    def test_document_not_found_returns_gracefully(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        session = AsyncMock()
        session.get = AsyncMock(return_value=None)
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_local.return_value = session

        asyncio.run(_run_indexing(document_id, customer_id, task_id="test-task-id"))

        session.get.assert_called_once()

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.embed_document_chunk")
    def test_existing_chunks_are_deleted_on_reindex(
        self,
        mock_embed_task,
        mock_chunk_text,
        mock_get_extractor,
        mock_get_storage,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id)
        old_chunk = MagicMock(spec=KnowledgeChunk)

        session = AsyncMock()
        session.get = AsyncMock(return_value=doc)
        session.add = MagicMock()
        session.delete = AsyncMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()

        mock_execute_result = MagicMock()
        mock_execute_result.scalars.return_value = [old_chunk]
        session.execute = AsyncMock(return_value=mock_execute_result)

        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_local.return_value = session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"test content"
        mock_get_storage.return_value = mock_storage

        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "test content"
        mock_get_extractor.return_value = mock_extractor

        mock_chunk_text.return_value = ["new_chunk1"]

        asyncio.run(_run_indexing(document_id, customer_id, task_id="test-task-id"))

        session.delete.assert_called_once_with(old_chunk)
        assert doc.status == "processing"
        mock_embed_task.delay.assert_called_once_with(
            document_id=document_id,
            customer_id=customer_id,
            parent_task_id="test-task-id",
        )

    @patch("app.tasks.indexer._run_indexing")
    def test_celery_task_calls_run_indexing(
        self, mock_run_indexing, document_id, customer_id
    ):
        mock_run_indexing.return_value = None

        result = index_knowledge_document(document_id, customer_id)

        mock_run_indexing.assert_called_once_with(document_id, customer_id, task_id=ANY)
        assert f"Document {document_id} indexed successfully" in result


class TestEmbeddingTask:
    @staticmethod
    def _make_session(doc, chunks):
        session = AsyncMock()
        session.get = AsyncMock(return_value=doc)
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = chunks
        session.execute = AsyncMock(return_value=mock_result)
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        return session

    @staticmethod
    def _make_chunk(content: str):
        chunk = MagicMock(spec=KnowledgeChunk)
        chunk.content = content
        chunk.embedding = None
        return chunk

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_embeds_chunks_and_sets_status_ready(
        self,
        mock_create_adapter,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id, status="processing")
        chunks = [self._make_chunk("chunk1"), self._make_chunk("chunk2")]
        session = self._make_session(doc, chunks)
        mock_session_local.return_value = session

        vectors = [[0.1] * 1536, [0.2] * 1536]
        mock_adapter = MagicMock()
        mock_adapter.embed = AsyncMock(return_value=vectors)
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(
            _run_embedding(document_id, customer_id, parent_task_id="test-parent-id")
        )

        mock_adapter.embed.assert_awaited_once_with(["chunk1", "chunk2"])
        assert [c.embedding for c in chunks] == vectors
        assert doc.status == "completed"
        session.commit.assert_called_once()

    @patch("app.tasks.indexer.SessionLocal")
    def test_no_chunks_sets_status_ready(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id, status="processing")
        session = self._make_session(doc, [])
        mock_session_local.return_value = session

        asyncio.run(
            _run_embedding(document_id, customer_id, parent_task_id="test-parent-id")
        )

        assert doc.status == "completed"
        session.commit.assert_called_once()

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_embedding_error_sets_status_error(
        self,
        mock_create_adapter,
        mock_session_local,
        document_id,
        customer_id,
    ):
        doc = make_mock_doc(document_id, customer_id, status="processing")
        chunks = [self._make_chunk("chunk1")]
        session = self._make_session(doc, chunks)
        mock_session_local.return_value = session

        mock_adapter = MagicMock()
        mock_adapter.embed = AsyncMock(side_effect=Exception("embedding failed"))
        mock_create_adapter.return_value = mock_adapter

        with pytest.raises(Exception, match="embedding failed"):
            asyncio.run(
                _run_embedding(
                    document_id, customer_id, parent_task_id="test-parent-id"
                )
            )

        assert doc.status == "failed"
        session.rollback.assert_called()

    @patch("app.tasks.indexer.SessionLocal")
    def test_document_not_found_returns_gracefully(
        self,
        mock_session_local,
        document_id,
        customer_id,
    ):
        session = AsyncMock()
        session.get = AsyncMock(return_value=None)
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_local.return_value = session

        asyncio.run(
            _run_embedding(document_id, customer_id, parent_task_id="test-parent-id")
        )

        session.get.assert_called_once()

    @patch("app.tasks.indexer._run_embedding")
    def test_celery_task_calls_run_embedding(
        self, mock_run_embedding, document_id, customer_id
    ):
        mock_run_embedding.return_value = None

        result = embed_document_chunk(document_id, customer_id)

        mock_run_embedding.assert_called_once_with(document_id, customer_id, ANY)
        assert f"Document {document_id} embedded successfully" in result
