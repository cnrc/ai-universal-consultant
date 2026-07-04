import uuid

import pytest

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
        status="ready",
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
