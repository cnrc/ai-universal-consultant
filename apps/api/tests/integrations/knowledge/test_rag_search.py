import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.core.enums import DocumentStatus
from app.integrations.embeddings.hash import embed_text as _hash_embed
from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.repositories.base import BaseRepository
from app.services.knowledge.rag import RagService
from app.models.phase2 import CustomerAccount

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "RAG Test Tenant") -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


async def _create_doc(session, customer_id: uuid.UUID, file_name: str) -> uuid.UUID:
    doc = KnowledgeDocument(
        customer_id=customer_id,
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
        status=DocumentStatus.READY.value,
    )
    session.add(doc)
    await session.flush()
    await session.refresh(doc)
    return doc.id


async def _create_chunk(
    session,
    customer_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_index: int,
    content: str,
) -> None:
    embedding = _hash_embed(content)
    chunk = KnowledgeChunk(
        customer_id=customer_id,
        document_id=document_id,
        chunk_index=chunk_index,
        content=content,
        embedding=embedding,
    )
    session.add(chunk)


async def _index_document(
    session_factory,
    document_id: uuid.UUID,
    customer_id: uuid.UUID,
    content: str,
) -> None:
    """Прогоняет документ через весь пайплайн индексации (parse -> chunk -> embed -> index)."""
    import app.tasks.indexer as indexer_module

    mock_storage = MagicMock()
    mock_storage.get_bytes.return_value = content.encode("utf-8")
    mock_storage.put_bytes.return_value = None

    extractor = MagicMock()
    extractor.extract.return_value = content

    adapter = MagicMock()

    async def fake_embed(texts, budget=None):
        return [_hash_embed(t) for t in texts]

    adapter.embed = fake_embed

    with patch.object(
        indexer_module, "get_storage_client", return_value=mock_storage
    ), patch.object(
        indexer_module, "get_extractor", return_value=extractor
    ), patch.object(
        indexer_module, "create_embedding_adapter", return_value=adapter
    ), patch.object(
        indexer_module, "SessionLocal", session_factory
    ), patch.object(
        indexer_module.chunk_document, "delay", return_value=MagicMock(id="child-chunk")
    ), patch.object(
        indexer_module.embed_document, "delay", return_value=MagicMock(id="child-embed")
    ), patch.object(
        indexer_module.index_document, "delay", return_value=MagicMock(id="child-index")
    ):
        await indexer_module._run_parsing(
            str(document_id), str(customer_id), task_id="test-task-parse"
        )
        await indexer_module._run_chunking(
            str(document_id), str(customer_id), parent_task_id="test-task-chunk"
        )
        await indexer_module._run_embedding(
            str(document_id), str(customer_id), parent_task_id="test-task-embed"
        )
        await indexer_module._run_indexing(
            str(document_id), str(customer_id), task_id="test-task-index"
        )


class TestRagSearch:
    async def test_tenant_isolation_same_text(self, session_factory):
        async with session_factory() as session:
            tenant_a = await _create_tenant(session, "RAG Tenant A")
            tenant_b = await _create_tenant(session, "RAG Tenant B")

            text = "Product warranty lasts for 24 months from the date of purchase."

            doc_a = await _create_doc(session, tenant_a, "warranty_a.txt")
            await _create_chunk(session, tenant_a, doc_a, 0, text)

            doc_b = await _create_doc(session, tenant_b, "warranty_b.txt")
            await _create_chunk(session, tenant_b, doc_b, 0, text)

            await session.commit()

        async with session_factory() as session:
            svc_a = RagService(session, tenant_a)
            results_a = await svc_a.similarity_search("product warranty", top_k=5)

            assert len(results_a) == 1
            assert results_a[0].customer_id == tenant_a
            assert results_a[0].content == text

        async with session_factory() as session:
            svc_b = RagService(session, tenant_b)
            results_b = await svc_b.similarity_search("product warranty", top_k=5)

            assert len(results_b) == 1
            assert results_b[0].customer_id == tenant_b
            assert results_b[0].content == text

    async def test_tenant_isolation_no_leak(self, session_factory):
        async with session_factory() as session:
            tenant_a = await _create_tenant(session, "RAG Leak A")
            tenant_b = await _create_tenant(session, "RAG Leak B")

            text_a = "Confidential data for tenant A"
            text_b = "Confidential data for tenant B"

            doc_a = await _create_doc(session, tenant_a, "secret_a.txt")
            await _create_chunk(session, tenant_a, doc_a, 0, text_a)

            doc_b = await _create_doc(session, tenant_b, "secret_b.txt")
            await _create_chunk(session, tenant_b, doc_b, 0, text_b)

            await session.commit()

        async with session_factory() as session:
            svc_a = RagService(session, tenant_a)
            results_a = await svc_a.similarity_search("confidential data", top_k=5)

            for r in results_a:
                assert r.customer_id == tenant_a

            contents_a = [r.content for r in results_a]
            assert text_b not in contents_a

    async def test_relevance_returns_most_similar_first(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session, "RAG Relevance")
            doc = await _create_doc(session, cid, "topics.txt")

            target = "Neural networks are a subset of machine learning."
            distractor = "The weather today is sunny and warm."

            await _create_chunk(session, cid, doc, 0, distractor)
            await _create_chunk(session, cid, doc, 1, target)
            await session.commit()

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search(target, top_k=2)

            assert len(results) == 2
            assert results[0].content == target


class TestIndexingAndSearchFlow:
    async def test_index_document_then_search_finds_it(
        self,
        session_factory,
    ):
        async with session_factory() as session:
            cid = await _create_tenant(session, "Index Flow Search")
            doc = KnowledgeDocument(
                customer_id=cid,
                file_name="test.txt",
                file_path="test.txt",
                status=DocumentStatus.UPLOADED.value,
            )
            session.add(doc)
            await session.flush()
            await session.refresh(doc)
            doc_id = doc.id
            await session.commit()

        content = (
            "Искусственные нейронные сети это математические модели, "
            "вдохновлённые биологическими нейронными сетями."
        )
        await _index_document(session_factory, doc_id, cid, content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.status == DocumentStatus.READY.value

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search(
                "нейронные сети математические модели", top_k=5
            )

            assert len(results) >= 1
            assert "нейронные сети" in results[0].content

    async def test_indexed_document_visible_only_to_own_tenant(self, session_factory):
        async with session_factory() as session:
            tenant_a = await _create_tenant(session, "Index Flow Tenant A")
            tenant_b = await _create_tenant(session, "Index Flow Tenant B")

            doc_a = KnowledgeDocument(
                customer_id=tenant_a,
                file_name="a.txt",
                file_path="a.txt",
                status=DocumentStatus.UPLOADED.value,
            )
            session.add(doc_a)
            await session.flush()
            await session.refresh(doc_a)
            doc_a_id = doc_a.id

            doc_b = KnowledgeDocument(
                customer_id=tenant_b,
                file_name="b.txt",
                file_path="b.txt",
                status=DocumentStatus.UPLOADED.value,
            )
            session.add(doc_b)
            await session.flush()
            await session.refresh(doc_b)
            doc_b_id = doc_b.id
            await session.commit()

        content = "Confidential data for tenant"
        await _index_document(session_factory, doc_a_id, tenant_a, content)
        await _index_document(session_factory, doc_b_id, tenant_b, content)

        async with session_factory() as session:
            svc_a = RagService(session, tenant_a)
            results_a = await svc_a.similarity_search("confidential data", top_k=5)

            for r in results_a:
                assert r.customer_id == tenant_a

            contents_a = [r.content for r in results_a]
            assert "Confidential data for tenant" in contents_a
