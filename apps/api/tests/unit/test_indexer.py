import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.tasks.indexer import _run_indexing, index_knowledge_document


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
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_success_sets_status_ready(
        self,
        mock_create_adapter,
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

        mock_adapter = MagicMock()
        mock_adapter.embed = AsyncMock(return_value=[[0.1] * 1536, [0.2] * 1536])
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_indexing(document_id, customer_id))

        assert doc.status == "ready"
        session.commit.assert_called_once()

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
            asyncio.run(_run_indexing(document_id, customer_id))

        assert doc.status == "error"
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

        asyncio.run(_run_indexing(document_id, customer_id))

        session.get.assert_called_once()

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_existing_chunks_are_deleted_on_reindex(
        self,
        mock_create_adapter,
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
        mock_adapter = MagicMock()
        mock_adapter.embed = AsyncMock(return_value=[[0.1] * 1536])
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_indexing(document_id, customer_id))

        session.delete.assert_called_once_with(old_chunk)
        assert doc.status == "ready"

    @patch("app.tasks.indexer._run_indexing")
    def test_celery_task_calls_run_indexing(
        self, mock_run_indexing, document_id, customer_id
    ):
        mock_run_indexing.return_value = None

        result = index_knowledge_document(document_id, customer_id)

        mock_run_indexing.assert_called_once_with(document_id, customer_id)
        assert f"Document {document_id} indexed successfully" in result

    @patch("app.tasks.indexer.SessionLocal")
    @patch("app.tasks.indexer.get_storage_client")
    @patch("app.tasks.indexer.get_extractor")
    @patch("app.tasks.indexer.chunk_text")
    @patch("app.tasks.indexer.create_embedding_adapter")
    def test_run_indexing_passes_background_request_budget(
        self,
        mock_create_adapter,
        mock_chunk_text,
        mock_get_extractor,
        mock_get_storage,
        mock_session_local,
        document_id,
        customer_id,
    ):
        from app.core.config import settings
        from app.core.request_context import TimeBudget

        doc = make_mock_doc(document_id, customer_id)
        session = make_mock_session(doc)
        mock_session_local.return_value = session

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"test content"
        mock_get_storage.return_value = mock_storage

        mock_extractor = MagicMock()
        mock_extractor.extract.return_value = "test content"
        mock_get_extractor.return_value = mock_extractor

        mock_chunk_text.return_value = ["chunk1"]
        mock_adapter = MagicMock()
        mock_adapter.embed = AsyncMock(return_value=[[0.1] * 1536])
        mock_create_adapter.return_value = mock_adapter

        asyncio.run(_run_indexing(document_id, customer_id))

        mock_adapter.embed.assert_called_once()
        _, kwargs = mock_adapter.embed.call_args
        passed_budget = kwargs.get("budget")
        assert isinstance(passed_budget, TimeBudget)
        assert passed_budget._budget == settings.BACKGROUND_REQUEST_BUDGET

    @pytest.mark.asyncio
    async def test_embedding_adapter_forwards_budget(self):
        from app.core.request_context import TimeBudget
        from app.tasks.embeddings import EmbeddingAdapterImpl

        adapter = EmbeddingAdapterImpl()
        budget = TimeBudget(300.0)

        with patch(
            "app.tasks.embeddings.embed_text", new_callable=AsyncMock
        ) as mock_embed:
            mock_embed.return_value = [0.1, 0.2]

            res_list = await adapter.embed(["test1", "test2"], budget=budget)
            assert len(res_list) == 2
            assert mock_embed.call_count == 2
            for call in mock_embed.call_args_list:
                assert call.kwargs.get("budget") is budget

            res_one = await adapter.embed_one("test3", budget=budget)
            assert res_one == [0.1, 0.2]
            assert mock_embed.call_args.kwargs.get("budget") is budget
