"""Revectorize на реальной БД вместе со стадиями embedding/indexing.

Юнит-тесты на моках не проверяют взаимодействие с версионированием чанков:
стадии индексатора сами решают, пропускать ли векторизацию, и работают с
чанками ``document_version``. Здесь действие сервиса проходит весь путь
CHUNKED -> EMBEDDED -> READY.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.enums import DocumentStatus
from app.models.phase2 import CustomerAccount, KnowledgeChunk, KnowledgeDocument
from app.services.knowledge.documents import KnowledgeService
from app.tasks import indexer

VEC = [0.1] * 1536


async def _seed(session, *, status, active_version, chunks=3, embedded=True):
    customer_id = uuid4()
    session.add(CustomerAccount(id=customer_id, name=f"org-{customer_id}"))
    await session.flush()
    doc = KnowledgeDocument(
        id=uuid4(),
        customer_id=customer_id,
        file_name="catalog.pdf",
        file_path=f"customers/{customer_id}/knowledge/x/catalog.pdf",
        status=status,
        progress=100 if status == DocumentStatus.READY else 50,
        chunk_count=chunks,
        embedded_chunk_count=chunks if embedded else 1,
        document_version=1,
        active_document_version=active_version,
        content_hash="h",
        embedding_provider="hash",
        embedding_model="m",
        embedding_version="old",
        chunking_version="c",
        error_code=None if status == DocumentStatus.READY else "embedding_failed",
        error_message=None if status == DocumentStatus.READY else "boom",
        finished_at=(
            datetime.now(timezone.utc) if status == DocumentStatus.READY else None
        ),
        parsed_at=datetime.now(timezone.utc),
    )
    session.add(doc)
    await session.flush()
    for i in range(chunks):
        session.add(
            KnowledgeChunk(
                customer_id=customer_id,
                document_id=doc.id,
                chunk_index=i,
                content=f"chunk {i}",
                embedding=VEC if (embedded or i == 0) else None,
                embedding_version="old" if (embedded or i == 0) else None,
                document_version=1,
            )
        )
    await session.commit()
    return customer_id, doc.id


async def _chunk_state(session, doc_id):
    rows = (
        await session.execute(
            select(
                KnowledgeChunk.document_version,
                func.count(),
                func.count(KnowledgeChunk.embedding),
            )
            .where(KnowledgeChunk.document_id == doc_id)
            .group_by(KnowledgeChunk.document_version)
        )
    ).all()
    return {v: (total, with_vec) for v, total, with_vec in rows}


def _service(session):
    service = KnowledgeService.__new__(KnowledgeService)
    service.db = session
    service.storage_client = MagicMock()
    service.max_file_size = 10 * 1024 * 1024
    service.allowed_extensions = {".pdf"}
    return service


async def _run_embed_and_index(session_factory, customer_id, doc_id):
    # SessionLocal приложения — глобальный пул, привязанный к loop'у первого
    # теста; стадиям подставляем сессии тестового engine (NullPool).
    with (
        patch.object(indexer, "dispatch_entries", AsyncMock()),
        patch.object(indexer, "SessionLocal", session_factory),
    ):
        await indexer._run_embedding(str(doc_id), str(customer_id), "root-task")
        await indexer._run_indexing(str(doc_id), str(customer_id), "root-task")


@pytest.mark.integration
async def test_revectorize_ready_document_is_blue_green(session_factory):
    async with session_factory() as s:
        customer_id, doc_id = await _seed(
            s, status=DocumentStatus.READY, active_version=1
        )

    with patch("app.services.knowledge.documents.dispatch_entries", AsyncMock()):
        async with session_factory() as s:
            doc = await _service(s).revectorize_document(customer_id, doc_id)
            assert doc.status == DocumentStatus.CHUNKED
            assert (doc.document_version, doc.active_document_version) == (2, 1)

    async with session_factory() as s:
        # Пока идёт пересчёт, действующая версия цела и остаётся в поиске.
        assert await _chunk_state(s, doc_id) == {1: (3, 3), 2: (3, 0)}

    await _run_embed_and_index(session_factory, customer_id, doc_id)

    async with session_factory() as s:
        doc = await s.get(KnowledgeDocument, doc_id)
        assert doc.status == DocumentStatus.READY
        assert (doc.document_version, doc.active_document_version) == (2, 2)
        assert doc.chunk_count == 3 and doc.error_code is None
        # Старая версия удалена только после успешной индексации.
        assert await _chunk_state(s, doc_id) == {2: (3, 3)}
        version = (
            await s.execute(select(KnowledgeChunk.embedding_version).limit(1))
        ).scalar_one()
        assert version != "old"  # векторы действительно пересчитаны


@pytest.mark.integration
async def test_revectorize_failed_first_run_resets_in_place(session_factory):
    async with session_factory() as s:
        customer_id, doc_id = await _seed(
            s,
            status=DocumentStatus.FAILED,
            active_version=None,
            embedded=False,
        )

    with patch("app.services.knowledge.documents.dispatch_entries", AsyncMock()):
        async with session_factory() as s:
            doc = await _service(s).revectorize_document(customer_id, doc_id)
            assert doc.status == DocumentStatus.CHUNKED
            assert doc.document_version == 1 and doc.active_document_version is None

    async with session_factory() as s:
        assert await _chunk_state(s, doc_id) == {1: (3, 0)}

    await _run_embed_and_index(session_factory, customer_id, doc_id)

    async with session_factory() as s:
        doc = await s.get(KnowledgeDocument, doc_id)
        assert doc.status == DocumentStatus.READY
        assert doc.active_document_version == 1
        assert await _chunk_state(s, doc_id) == {1: (3, 3)}


@pytest.mark.integration
async def test_repeated_revectorize_cleans_stale_target_version(session_factory):
    """Повтор после сбоя: остатки прошлой попытки (версия 2) не мешают."""
    async with session_factory() as s:
        customer_id, doc_id = await _seed(
            s, status=DocumentStatus.READY, active_version=1
        )
    with patch("app.services.knowledge.documents.dispatch_entries", AsyncMock()):
        async with session_factory() as s:
            await _service(s).revectorize_document(customer_id, doc_id)
        async with session_factory() as s:
            doc = await s.get(KnowledgeDocument, doc_id)
            doc.status = DocumentStatus.FAILED  # попытка упала
            doc.error_code = "embedding_failed"
            await s.commit()
        async with session_factory() as s:
            doc = await _service(s).revectorize_document(customer_id, doc_id)
            assert doc.document_version == 2

    async with session_factory() as s:
        assert await _chunk_state(s, doc_id) == {1: (3, 3), 2: (3, 0)}
