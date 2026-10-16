import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.core.enums import DocumentStatus
from app.integrations.embeddings.hash import embed_text as _hash_embed
from app.models.phase2 import KnowledgeDocument, KnowledgeChunk
from app.repositories.base import BaseRepository
from app.services.knowledge.rag import RagService
from app.models.phase2 import CustomerAccount
from app.tasks.outbox import clear_pending_outbox

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "RAG Test Tenant") -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


async def _create_doc(
    session,
    customer_id: uuid.UUID,
    file_name: str,
    *,
    status: DocumentStatus = DocumentStatus.READY,
    document_version: int = 1,
    active_document_version: int | None = 1,
) -> uuid.UUID:
    doc = KnowledgeDocument(
        customer_id=customer_id,
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
        status=status.value,
        document_version=document_version,
        active_document_version=active_document_version,
    )
    session.add(doc)
    await session.flush()
    await session.refresh(doc)
    return doc.id


async def _reopen_for_reindex(session, document_id: uuid.UUID) -> None:
    doc = await session.get(KnowledgeDocument, document_id, populate_existing=True)
    assert doc is not None
    doc.status = DocumentStatus.UPLOADED.value
    doc.finished_at = None
    await clear_pending_outbox(session, document_id=document_id)
    await session.commit()


async def _create_chunk(
    session,
    customer_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_index: int,
    content: str,
    document_version: int = 1,
) -> None:
    embedding = _hash_embed(content)
    chunk = KnowledgeChunk(
        customer_id=customer_id,
        document_id=document_id,
        chunk_index=chunk_index,
        content=content,
        embedding=embedding,
        document_version=document_version,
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

    async def fake_iter_embed_batches(texts, budget=None):
        from app.tasks.embeddings import split_into_batches

        for provider_batch in split_into_batches(texts):
            vectors = [_hash_embed(t) for t in provider_batch]
            yield [
                (texts.index(t), vector) for t, vector in zip(provider_batch, vectors)
            ]

    adapter.embed = fake_embed
    adapter.embed_batch = fake_embed
    adapter.iter_embed_batches = fake_iter_embed_batches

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


class TestDocumentVersioning:
    async def test_reindex_switches_to_new_version_atomically(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session, "Versioning Tenant")
            doc_id = await _create_doc(
                session,
                cid,
                "versioned.txt",
                status=DocumentStatus.UPLOADED,
                active_document_version=None,
            )
            await session.commit()

        old_content = "Старая версия документа про возврат товара за 14 дней."
        await _index_document(session_factory, doc_id, cid, old_content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.active_document_version == doc.document_version == 1

        async with session_factory() as session:
            await _reopen_for_reindex(session, doc_id)

        new_content = "Новая версия документа про возврат товара за 30 дней."
        await _index_document(session_factory, doc_id, cid, new_content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.document_version == 2
            assert doc.active_document_version == 2
            assert doc.status == DocumentStatus.READY.value

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search("возврат товара 30 дней", top_k=5)
            contents = [r.content for r in results]
            assert any("30 дней" in c for c in contents)

        async with session_factory() as session:
            from sqlalchemy import select

            result = await session.execute(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.document_id == doc_id,
                    KnowledgeChunk.customer_id == cid,
                )
            )
            versions = {c.document_version for c in result.scalars().all()}
            assert versions == {2}

    async def test_failed_reindex_keeps_previous_version_searchable(
        self, session_factory
    ):
        async with session_factory() as session:
            cid = await _create_tenant(session, "Failed Reindex Tenant")
            doc_id = await _create_doc(
                session,
                cid,
                "failing_reindex.txt",
                status=DocumentStatus.UPLOADED,
                active_document_version=None,
            )
            await session.commit()

        good_content = "Рабочая версия документа про доставку заказов."
        await _index_document(session_factory, doc_id, cid, good_content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            active_before = doc.active_document_version

        async with session_factory() as session:
            await _reopen_for_reindex(session, doc_id)

        import app.tasks.indexer as indexer_module

        mock_storage = MagicMock()
        mock_storage.get_bytes.return_value = b"new content that will fail embedding"
        mock_storage.put_bytes.return_value = None
        extractor = MagicMock()
        extractor.extract.return_value = (
            "Новый контент, который не пройдёт векторизацию."
        )

        failing_adapter = MagicMock()

        def failing_iter(texts, budget=None):
            class _FailingIterator:
                def __aiter__(self):
                    return self

                async def __anext__(self):
                    raise RuntimeError("provider unavailable")

            return _FailingIterator()

        failing_adapter.iter_embed_batches = failing_iter

        with patch.object(
            indexer_module, "get_storage_client", return_value=mock_storage
        ), patch.object(
            indexer_module, "get_extractor", return_value=extractor
        ), patch.object(
            indexer_module, "create_embedding_adapter", return_value=failing_adapter
        ), patch.object(
            indexer_module, "SessionLocal", session_factory
        ):
            await indexer_module._run_parsing(
                str(doc_id), str(cid), task_id="test-task-parse-2"
            )
            await indexer_module._run_chunking(
                str(doc_id), str(cid), parent_task_id="test-task-chunk-2"
            )
            with pytest.raises(RuntimeError, match="provider unavailable"):
                await indexer_module._run_embedding(
                    str(doc_id), str(cid), parent_task_id="test-task-embed-2"
                )

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.active_document_version == active_before
            assert doc.status != DocumentStatus.READY.value or (
                doc.active_document_version == active_before
            )

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search("доставка заказов", top_k=5)
            contents = [r.content for r in results]
            assert any("Рабочая версия" in c for c in contents)

    async def test_retrieval_excludes_non_active_versions(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session, "Mixed Versions Tenant")
            doc = KnowledgeDocument(
                customer_id=cid,
                file_name="mixed.txt",
                file_path="mixed.txt",
                status=DocumentStatus.READY.value,
                document_version=2,
                active_document_version=2,
            )
            session.add(doc)
            await session.flush()
            await session.refresh(doc)

            await _create_chunk(session, cid, doc.id, 0, "активная версия", 2)
            await _create_chunk(session, cid, doc.id, 0, "устаревшая версия", 1)
            await session.commit()

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search("активная версия", top_k=5)
            contents = [r.content for r in results]
            assert "активная версия" in contents
            assert "устаревшая версия" not in contents
            assert all(r.document_version == 2 for r in results)

    async def test_reindex_with_identical_content_keeps_version(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session, "Identical Reindex Tenant")
            doc_id = await _create_doc(
                session,
                cid,
                "identical.txt",
                status=DocumentStatus.UPLOADED,
                active_document_version=None,
            )
            await session.commit()

        same_content = "Документ про гарантийный срок 12 месяцев для покупателей."
        await _index_document(session_factory, doc_id, cid, same_content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.active_document_version == doc.document_version == 1
            first_hash = doc.content_hash
            first_chunk_count = doc.chunk_count
            assert first_hash is not None

        async with session_factory() as session:
            await _reopen_for_reindex(session, doc_id)

        await _index_document(session_factory, doc_id, cid, same_content)

        async with session_factory() as session:
            doc = await session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.document_version == 1
            assert doc.active_document_version == 1
            assert doc.status == DocumentStatus.READY.value
            assert doc.content_hash == first_hash
            assert doc.chunk_count == first_chunk_count

        async with session_factory() as session:
            from sqlalchemy import select

            result = await session.execute(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.document_id == doc_id,
                    KnowledgeChunk.customer_id == cid,
                )
            )
            chunks = result.scalars().all()
            assert {c.document_version for c in chunks} == {1}
            assert all(c.embedding is not None for c in chunks)

        async with session_factory() as session:
            svc = RagService(session, cid)
            results = await svc.similarity_search(
                "гарантийный срок 12 месяцев", top_k=5
            )
            contents = [r.content for r in results]
            assert any("12 месяцев" in c for c in contents)
