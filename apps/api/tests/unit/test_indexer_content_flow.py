import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf._page import PageObject

from app.core.config import settings
from app.core.enums import DocumentErrorCode, DocumentStatus, TaskStage
from app.models.phase2 import KnowledgeChunk, KnowledgeDocument, PipelineOutbox
from app.tasks import indexer
from app.tasks.chunker import TextChunk, count_tokens, get_chunking_version
from app.tasks.document_blocks import (
    ExtractedDocument,
    deserialize_extracted_document,
    serialize_extracted_document,
)
from app.tasks.extractor import EmptyDocumentError, get_parser_version


class MemoryStorage:
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects = dict(objects or {})
        self.puts: list[tuple[str, bytes, str | None]] = []

    def get_bytes(self, key: str) -> bytes:
        return self.objects[key]

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        self.objects[key] = data
        self.puts.append((key, data, content_type))


class FakeSession:
    def __init__(
        self, doc, *, existing_chunks=None, unembedded=None, scalar_value=0
    ) -> None:
        self.doc = doc
        self.added: list = []
        session = AsyncMock()
        session.get = AsyncMock(return_value=doc)
        session.add = MagicMock(side_effect=self._record_add)
        session.delete = AsyncMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        session.scalar = AsyncMock(return_value=scalar_value)

        mock_result = MagicMock()
        if existing_chunks is not None:
            mock_result.scalars.return_value = existing_chunks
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
        return [obj for obj in self.added if isinstance(obj, PipelineOutbox)]

    @property
    def added_chunks(self) -> list:
        return [obj for obj in self.added if isinstance(obj, KnowledgeChunk)]


def make_doc(doc_id: str, cust_id: str, status: str) -> MagicMock:
    doc = MagicMock(spec=KnowledgeDocument)
    doc.id = UUID(doc_id)
    doc.customer_id = UUID(cust_id)
    doc.status = status
    doc.file_path = f"customers/{cust_id}/knowledge/{doc_id}/doc.txt"
    doc.file_name = "doc.txt"
    doc.source_url = None
    doc.parsed_artifact_path = None
    doc.parser_version = None
    doc.chunk_count = 0
    doc.embedded_chunk_count = 0
    doc.progress = 0
    doc.started_at = None
    doc.finished_at = None
    doc.parsed_at = None
    doc.error_code = None
    doc.error_message = None
    doc.content_hash = None
    doc.embedding_provider = None
    doc.embedding_model = None
    doc.embedding_version = None
    doc.chunking_version = None
    doc.document_version = 1
    doc.active_document_version = None
    return doc


def _new_ids() -> tuple[str, str]:
    return str(uuid4()), str(uuid4())


def _docx_with_structure() -> bytes:
    doc = Document()
    doc.add_heading("Введение", level=1)
    doc.add_paragraph("Первый абзац с важным текстом.")
    doc.add_heading("Подраздел", level=2)
    doc.add_paragraph(" ".join(f"слово{i}" for i in range(120)))
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "H1"
    table.cell(0, 1).text = "H2"
    table.cell(1, 0).text = "v1"
    table.cell(1, 1).text = "v2"
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    writer.add_outline_item("Введение", 0)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _empty_docx() -> bytes:
    buf = BytesIO()
    Document().save(buf)
    return buf.getvalue()


def _blank_pdf_with_bookmark() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_outline_item("Только закладка", 0)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


async def _run_parse_with_session(doc, storage, session, side_effect=None):
    with patch.object(
        indexer, "get_storage_client", return_value=storage
    ), patch.object(indexer, "SessionLocal", return_value=session), patch.object(
        indexer, "enqueue_stage", new_callable=AsyncMock
    ), patch.object(
        indexer, "dispatch_entries", new_callable=AsyncMock
    ):
        if side_effect is not None:
            with patch.object(PageObject, "extract_text", side_effect=side_effect):
                return await indexer._run_parsing(
                    str(doc.id), str(doc.customer_id), task_id="task-parse"
                )
        return await indexer._run_parsing(
            str(doc.id), str(doc.customer_id), task_id="task-parse"
        )


async def _run_chunk_with_session(
    doc, storage, session, customer_id: str | None = None, **chunk_patches
):
    started = []
    try:
        with patch.object(
            indexer, "get_storage_client", return_value=storage
        ), patch.object(indexer, "SessionLocal", return_value=session), patch.object(
            indexer, "enqueue_stage", new_callable=AsyncMock
        ), patch.object(
            indexer, "dispatch_entries", new_callable=AsyncMock
        ):
            for target, kwargs in chunk_patches.items():
                patcher = patch.object(indexer, target, **kwargs)
                patcher.start()
                started.append(patcher)
            return await indexer._run_chunking(
                str(doc.id),
                customer_id or str(doc.customer_id),
                parent_task_id="parent-task",
            )
    finally:
        for patcher in reversed(started):
            patcher.stop()


class TestEndToEndExtractionChunkingPersistence:
    async def test_docx_extraction_to_chunks_persists_all_metadata(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.UPLOADED)
        doc.file_name = "structured.docx"
        doc.file_path = f"customers/{customer_id}/knowledge/{doc_id}/structured.docx"
        doc.source_url = "https://example.com/docs/" + "очень-длинный-путь-" * 60
        storage = MemoryStorage({doc.file_path: _docx_with_structure()})
        fake = FakeSession(doc)
        doc.status = DocumentStatus.UPLOADED

        await _run_parse_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.PARSED
        assert doc.parsed_artifact_path == doc.file_path + ".parsed.txt"
        assert doc.parser_version == get_parser_version()
        artifact_raw = storage.objects[doc.parsed_artifact_path].decode("utf-8")
        extracted = deserialize_extracted_document(artifact_raw)
        assert extracted is not None
        assert extracted.has_indexable_content()

        await _run_chunk_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.CHUNKED
        chunks = fake.added_chunks
        assert chunks
        assert doc.chunk_count == len(chunks)
        assert doc.chunking_version == get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        )
        assert doc.content_hash is not None
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        for chunk in chunks:
            assert chunk.customer_id == UUID(customer_id)
            assert chunk.document_id == UUID(doc_id)
            assert chunk.document_version == 1
            assert chunk.source == doc.source_url
            assert len(chunk.source) > 500
            assert chunk.embedding is None
            assert chunk.embedding_version is None
            assert chunk.page is None
            assert chunk.token_count == count_tokens(chunk.content)
            assert chunk.token_count <= settings.KNOWLEDGE_CHUNK_SIZE
        sub_chunk = next(c for c in chunks if "слово" in c.content)
        assert sub_chunk.section == "Введение > Подраздел"
        assert sub_chunk.heading == "Подраздел"
        table_chunk = next(c for c in chunks if "| H1 | H2 |" in c.content)
        assert "| v1 | v2 |" in table_chunk.content

    async def test_pdf_extraction_to_chunks_persists_pages_and_sections(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.UPLOADED)
        doc.file_name = "doc.pdf"
        doc.file_path = f"customers/{customer_id}/knowledge/{doc_id}/doc.pdf"
        storage = MemoryStorage({doc.file_path: _pdf_bytes()})
        fake = FakeSession(doc)
        doc.status = DocumentStatus.UPLOADED

        await _run_parse_with_session(
            doc,
            storage,
            fake.session,
            side_effect=["Введение\nТекст введения.", "Текст второй страницы."],
        )
        assert doc.status == DocumentStatus.PARSED
        await _run_chunk_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.CHUNKED
        chunks = fake.added_chunks
        assert {c.page for c in chunks} == {1, 2}
        first = next(c for c in chunks if "Текст введения" in c.content)
        assert first.page == 1
        assert first.section == "Введение"
        assert first.heading == "Введение"
        second = next(c for c in chunks if "второй страницы" in c.content)
        assert second.page == 2
        assert second.section == "Введение"
        assert second.source == doc.file_name
        assert all(c.token_count == count_tokens(c.content) for c in chunks)

    async def test_chunking_version_change_rebuilds_version_without_mixing(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        doc.document_version = 1
        doc.active_document_version = 1
        doc.content_hash = indexer._compute_content_hash("artifact text")
        doc.embedding_provider = settings.EMBEDDING_PROVIDER
        doc.embedding_model = settings.EMBEDDING_MODEL
        doc.embedding_version = settings.EMBEDDING_VERSION
        doc.chunking_version = "v1-cs1000-ov200"
        active_chunk = MagicMock(spec=KnowledgeChunk)
        active_chunk.document_version = 1
        fake = FakeSession(doc, existing_chunks=[active_chunk])
        storage = MemoryStorage({doc.parsed_artifact_path: b"artifact text"})

        new_chunks = [
            TextChunk(
                content="новый чанк",
                chunk_index=0,
                page=1,
                section="Intro",
                heading="Intro",
                token_count=count_tokens("новый чанк"),
            )
        ]
        await _run_chunk_with_session(
            doc,
            storage,
            fake.session,
            chunk_text={"return_value": new_chunks},
        )

        assert doc.document_version == 2
        assert doc.active_document_version == 1
        assert doc.status == DocumentStatus.CHUNKED
        assert doc.chunking_version == get_chunking_version(
            settings.KNOWLEDGE_CHUNK_SIZE, settings.KNOWLEDGE_CHUNK_OVERLAP
        )
        fake.session.delete.assert_not_called()
        added = fake.added_chunks
        assert len(added) == 1
        assert added[0].document_version == 2
        assert added[0].content == "новый чанк"
        assert added[0].heading == "Intro"
        assert added[0].section == "Intro"
        assert added[0].page == 1

    async def test_failed_chunking_keeps_active_version_and_existing_chunks(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        doc.document_version = 1
        doc.active_document_version = 1
        doc.content_hash = "old-hash"
        doc.chunk_count = 2
        active_chunk = MagicMock(spec=KnowledgeChunk)
        active_chunk.document_version = 1
        fake = FakeSession(doc, existing_chunks=[active_chunk])
        storage = MemoryStorage({doc.parsed_artifact_path: b"fresh content"})

        with pytest.raises(ValueError, match="boom"):
            await _run_chunk_with_session(
                doc,
                storage,
                fake.session,
                chunk_text={"side_effect": ValueError("boom")},
            )

        assert doc.status == DocumentStatus.CHUNKING
        assert doc.active_document_version == 1
        assert doc.document_version == 1
        assert doc.chunk_count == 2
        assert fake.added_chunks == []
        assert fake.outbox_entries == []
        assert active_chunk.document_version == 1


class TestEmptyAndServiceMarkerDocuments:
    @pytest.mark.parametrize(
        ("file_name", "content", "side_effect"),
        [
            ("empty.txt", b"", None),
            ("spaces.txt", b" \n\t\r\n", None),
            ("empty.docx", _empty_docx(), None),
            ("empty.pdf", _pdf_bytes(), ["", ""]),
            ("bookmarks.pdf", _blank_pdf_with_bookmark(), [""]),
        ],
    )
    async def test_unextractable_document_fails_parse_and_is_not_ready(
        self, file_name, content, side_effect
    ):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.UPLOADED)
        doc.file_name = file_name
        doc.file_path = f"customers/{customer_id}/knowledge/{doc_id}/{file_name}"
        storage = MemoryStorage({doc.file_path: content})
        fake = FakeSession(doc)

        with pytest.raises(EmptyDocumentError):
            await _run_parse_with_session(
                doc, storage, fake.session, side_effect=side_effect
            )

        assert doc.status == DocumentStatus.PARSING
        assert doc.status != DocumentStatus.READY
        assert doc.parsed_artifact_path is None
        assert storage.puts == []
        assert fake.outbox_entries == []

    @pytest.mark.parametrize(
        "artifact_text",
        [
            "\ue000PAGE:1\ue001\n\n\ue000PAGE:2\ue001\n",
            "[Страница 1]\n\n[Страница 2]\n",
        ],
    )
    async def test_service_marker_only_artifact_does_not_become_ready(
        self, artifact_text
    ):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        storage = MemoryStorage(
            {doc.parsed_artifact_path: artifact_text.encode("utf-8")}
        )
        fake = FakeSession(doc)

        with pytest.raises(ValueError, match="не содержит извлекаемого текста"):
            await _run_chunk_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.CHUNKING
        assert doc.status != DocumentStatus.READY
        assert fake.added_chunks == []
        assert fake.outbox_entries == []

    async def test_empty_structured_artifact_does_not_become_ready(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        artifact = serialize_extracted_document(ExtractedDocument()).encode("utf-8")
        storage = MemoryStorage({doc.parsed_artifact_path: artifact})
        fake = FakeSession(doc)

        with pytest.raises(EmptyDocumentError):
            await _run_chunk_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.CHUNKING
        assert fake.added_chunks == []
        assert fake.outbox_entries == []

    def test_indexing_rejects_document_without_chunks(self):
        document_id, customer_id = _new_ids()
        doc = make_doc(document_id, customer_id, DocumentStatus.EMBEDDED)
        doc.chunk_count = 0
        fake = FakeSession(doc, unembedded=None)

        with (
            patch.object(indexer, "SessionLocal", return_value=fake.session),
            pytest.raises(RuntimeError, match="no indexable chunks"),
        ):
            asyncio.run(
                indexer._run_indexing(document_id, customer_id, task_id="task-1")
            )

        assert doc.status != DocumentStatus.READY
        assert doc.active_document_version is None

    def test_empty_document_terminal_failure_uses_parse_error_mechanism(self):
        document_id, customer_id = _new_ids()
        doc = make_doc(document_id, customer_id, DocumentStatus.PARSING.value)
        fake = FakeSession(doc)

        with patch.object(indexer, "SessionLocal", return_value=fake.session):
            asyncio.run(
                indexer._mark_parent_terminal_failure(
                    task_id="task-1",
                    customer_id=customer_id,
                    document_id=document_id,
                    stage=TaskStage.PARSE,
                    message="Документ не содержит извлекаемого текста",
                )
            )

        assert doc.status == DocumentStatus.FAILED.value
        assert doc.error_code == DocumentErrorCode.PARSE_ERROR
        assert doc.finished_at is not None

    async def test_parse_error_isolated_from_other_document(self):
        bad_id, customer_id = _new_ids()
        bad_doc = make_doc(bad_id, customer_id, DocumentStatus.UPLOADED)
        bad_doc.file_name = "empty.txt"
        bad_doc.file_path = f"customers/{customer_id}/knowledge/{bad_id}/empty.txt"
        bad_storage = MemoryStorage({bad_doc.file_path: b""})
        bad_fake = FakeSession(bad_doc)

        with pytest.raises(EmptyDocumentError):
            await _run_parse_with_session(bad_doc, bad_storage, bad_fake.session)
        assert bad_doc.status == DocumentStatus.PARSING

        good_id, good_customer = _new_ids()
        good_doc = make_doc(good_id, good_customer, DocumentStatus.UPLOADED)
        good_doc.file_name = "good.docx"
        good_doc.file_path = f"customers/{good_customer}/knowledge/{good_id}/good.docx"
        good_storage = MemoryStorage({good_doc.file_path: _docx_with_structure()})
        good_fake = FakeSession(good_doc)

        await _run_parse_with_session(good_doc, good_storage, good_fake.session)
        assert good_doc.status == DocumentStatus.PARSED
        assert good_doc.parsed_artifact_path is not None
        assert good_storage.puts


class TestSourceAlignmentAndTenantScope:
    @pytest.mark.parametrize(
        ("source_url", "expected_source"),
        [
            ("https://example.com/" + "a" * 900, "https://example.com/" + "a" * 900),
            ("https://example.com/normal-doc", "https://example.com/normal-doc"),
            (None, "doc.txt"),
        ],
    )
    async def test_source_long_url_normal_url_and_filename_fallback(
        self, source_url, expected_source
    ):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        doc.source_url = source_url
        storage = MemoryStorage(
            {doc.parsed_artifact_path: b"# Section\n\nSome indexing content."}
        )
        fake = FakeSession(doc)

        await _run_chunk_with_session(doc, storage, fake.session)

        assert doc.status == DocumentStatus.CHUNKED
        chunks = fake.added_chunks
        assert chunks
        assert all(chunk.source == expected_source for chunk in chunks)
        if source_url and len(source_url) > 500:
            assert len(chunks[0].source or "") > 500
        assert all(chunk.customer_id == UUID(customer_id) for chunk in chunks)
        assert all(chunk.document_id == UUID(doc_id) for chunk in chunks)
        assert all(chunk.document_version == 1 for chunk in chunks)
        assert all(chunk.heading == "Section" for chunk in chunks)
        assert all(chunk.token_count == count_tokens(chunk.content) for chunk in chunks)

    async def test_chunking_skips_document_of_other_tenant(self):
        doc_id, customer_id = _new_ids()
        doc = make_doc(doc_id, customer_id, DocumentStatus.PARSED)
        doc.customer_id = uuid4()
        doc.parsed_artifact_path = doc.file_path + ".parsed.txt"
        doc.parser_version = get_parser_version()
        storage = MemoryStorage({doc.parsed_artifact_path: b"tenant secret"})
        fake = FakeSession(doc)

        await _run_chunk_with_session(
            doc,
            storage,
            fake.session,
            customer_id=customer_id,
            chunk_text={"return_value": []},
        )

        assert doc.status == DocumentStatus.PARSED
        assert fake.added_chunks == []
        assert fake.outbox_entries == []
