from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pypdf import PdfWriter
from pypdf._page import PageObject

from app.tasks.chunker import chunk_text
from app.tasks.document_blocks import (
    ExtractedBlock,
    ExtractedDocument,
    deserialize_extracted_document,
    parse_plain_text_blocks,
    serialize_extracted_document,
)
from app.tasks.extractor import (
    DocxExtractor,
    PdfExtractor,
    TxtExtractor,
    get_parser_version,
)

_PDF_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "pdf"


def _pdf_fixture(name: str) -> bytes:
    return (_PDF_FIXTURES / name).read_bytes()


def _docx_bytes(doc: Any) -> bytes:
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _mark_row_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def _set_row_grid(row, *, before: int = 0, after: int = 0) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    if before:
        grid_before = OxmlElement("w:gridBefore")
        grid_before.set(qn("w:val"), str(before))
        tr_pr.append(grid_before)
    if after:
        grid_after = OxmlElement("w:gridAfter")
        grid_after.set(qn("w:val"), str(after))
        tr_pr.append(grid_after)


def _remove_row_cells(row, indices: list[int]) -> None:
    tr = row._tr
    tcs = list(tr.tc_lst)
    for index in sorted(indices, reverse=True):
        tr.remove(tcs[index])


def _add_numbering(paragraph, num_id: int, ilvl: int = 0) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl")
    ilvl_el.set(qn("w:val"), str(ilvl))
    num_pr.append(ilvl_el)
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.append(num_id_el)
    ppr.append(num_pr)


def _register_custom_numbering(
    doc: Any,
    *,
    num_id: int,
    abstract_id: int,
    start: int = 1,
    start_override: int | None = None,
    levels: dict[int, tuple[str, int, str]] | None = None,
    lvl_restarts: dict[int, int] | None = None,
) -> None:
    numbering = doc.part.numbering_part.element
    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), str(abstract_id))
    level_defs = levels or {0: ("decimal", start, "%1.")}
    for ilvl in sorted(level_defs):
        fmt_value, start_value, lvl_text_value = level_defs[ilvl]
        lvl = OxmlElement("w:lvl")
        lvl.set(qn("w:ilvl"), str(ilvl))
        start_el = OxmlElement("w:start")
        start_el.set(qn("w:val"), str(start_value))
        lvl.append(start_el)
        fmt = OxmlElement("w:numFmt")
        fmt.set(qn("w:val"), fmt_value)
        lvl.append(fmt)
        lvl_text = OxmlElement("w:lvlText")
        lvl_text.set(qn("w:val"), lvl_text_value)
        lvl.append(lvl_text)
        if lvl_restarts and ilvl in lvl_restarts:
            restart = OxmlElement("w:lvlRestart")
            restart.set(qn("w:val"), str(lvl_restarts[ilvl]))
            lvl.append(restart)
        abstract.append(lvl)
    first_num = numbering.find(qn("w:num"))
    if first_num is not None:
        numbering.insert(list(numbering).index(first_num), abstract)
    else:
        numbering.append(abstract)

    num = OxmlElement("w:num")
    num.set(qn("w:numId"), str(num_id))
    abstract_ref = OxmlElement("w:abstractNumId")
    abstract_ref.set(qn("w:val"), str(abstract_id))
    num.append(abstract_ref)
    if start_override is not None:
        override = OxmlElement("w:lvlOverride")
        override.set(qn("w:ilvl"), "0")
        start_override_el = OxmlElement("w:startOverride")
        start_override_el.set(qn("w:val"), str(start_override))
        override.append(start_override_el)
        num.append(override)
    numbering.append(num)


def _make_pdf(
    page_texts: list[str], outline: list[tuple[str, int, str | None]]
) -> bytes:
    writer = PdfWriter()
    for _ in page_texts:
        writer.add_blank_page(width=200, height=200)
    parents: dict[str, Any] = {}
    for title, page_index, parent_title in outline:
        if parent_title is not None:
            item = writer.add_outline_item(
                title, page_index, parent=parents[parent_title]
            )
        else:
            item = writer.add_outline_item(title, page_index)
        parents[title] = item
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _extract_pdf_document(pdf_bytes: bytes, page_texts: list[str]) -> ExtractedDocument:
    with patch.object(PageObject, "extract_text", side_effect=page_texts):
        return PdfExtractor().extract_document(pdf_bytes)


def _extract_pdf_plain_text(pdf_bytes: bytes, page_texts: list[str]) -> str:
    with patch.object(PageObject, "extract_text", side_effect=page_texts):
        return PdfExtractor().extract(pdf_bytes)


def test_get_parser_version_is_stable_sha256_hex():
    v1 = get_parser_version()
    v2 = get_parser_version()

    assert v1 == v2
    assert len(v1) == 64
    assert all(c in "0123456789abcdef" for c in v1)


class TestNormalization:
    def test_txt_normalizes_safely_and_preserves_meaningful_content(self):
        raw = (
            "\ufeff  Первый\tстрока\r\n\r\n\r\n"
            "Вторая \u00ad \u200d \u200c \u200e \u200f \u2060 строка\u0001\n"
        )
        result = TxtExtractor().extract(raw.encode("utf-8"))

        # Ведущие отступы и значимые Unicode-символы сохранены.
        assert result.startswith("  Первый строка")
        assert "Вторая \u00ad \u200d \u200c \u200e \u200f \u2060 строка" in result
        assert "\r" not in result
        assert "\n\n\n" not in result
        # Управляющий символ заменён пробелом, а не удалён вместе с текстом.
        assert "строка" in result

    def test_txt_nfc_normalization_preserves_zwj_zwnj(self):
        raw = "e\u0301 \u200d \u200c"
        result = TxtExtractor().extract(raw.encode("utf-8"))
        assert result == "\u00e9 \u200d \u200c"

    def test_no_break_spaces_are_not_normalized_to_ascii_space(self):
        raw = "a\u00a0b\u202fc\u2007d  e"
        result = TxtExtractor().extract(raw.encode("utf-8"))
        assert result == "a\u00a0b\u202fc\u2007d e"
        from app.tasks.extractor import _normalize_text

        assert _normalize_text("a\u00a0b\u202fc") == "a\u00a0b\u202fc"

    def test_indentation_preserved_in_structured_txt_blocks(self):
        raw = "  indented line\n\tsecond line\n- item\n  nested continuation"
        result = TxtExtractor().extract(raw.encode("utf-8"))
        assert "  indented line" in result
        assert "\tsecond line" in result
        assert "  nested continuation" in result


class TestTxtExtraction:
    def test_txt_extract_detects_headings_lists_and_tables(self):
        doc = TxtExtractor().extract_document(
            b"# Title\n\n## Sub\n\n- item one\n  continuation\n\n"
            b"| H1 | H2 |\n| --- | --- |\n| a | b |\n"
        )
        kinds = [block.kind for block in doc.blocks]
        assert "heading" in kinds
        assert "list" in kinds
        assert "table" in kinds
        heading_sub = next(
            block
            for block in doc.blocks
            if block.kind == "heading" and block.text == "Sub"
        )
        assert heading_sub.level == 2
        list_block = next(block for block in doc.blocks if block.kind == "list")
        assert "- item one\n  continuation" in list_block.text
        table_block = next(block for block in doc.blocks if block.kind == "table")
        assert table_block.rows == (("H1", "H2"), ("---", "---"), ("a", "b"))
        assert table_block.header_rows == 2

    def test_txt_markers_are_preserved_and_never_create_fake_pages(self):
        raw = ("Перед\n\n[Страница 42]\n\nПосле\n\n" "\ue000PAGE:7\ue001").encode(
            "utf-8"
        )
        extractor = TxtExtractor()
        doc = extractor.extract_document(raw)
        assert doc.blocks
        assert all(block.page is None for block in doc.blocks)

        structured_chunks = chunk_text(doc, chunk_size=200, overlap=0)
        assert all(chunk.page is None for chunk in structured_chunks)
        joined = "\n".join(chunk.content for chunk in structured_chunks)
        assert "[Страница 42]" in joined
        assert "\ue000PAGE:7\ue001" in joined

        plain = extractor.extract(raw)
        plain_chunks = chunk_text(plain, chunk_size=200, overlap=0)
        assert all(chunk.page is None for chunk in plain_chunks)
        plain_joined = "\n".join(chunk.content for chunk in plain_chunks)
        assert "[Страница 42]" in plain_joined
        assert "\ue000PAGE:7\ue001" in plain_joined

    def test_txt_heading_named_like_page_marker_is_content(self):
        raw = "Обычный текст\n[Страница 1]\nПродолжение".encode()
        chunks = chunk_text(TxtExtractor().extract(raw), chunk_size=200, overlap=0)
        assert len(chunks) == 1
        assert chunks[0].page is None
        assert "[Страница 1]" in chunks[0].content

    def test_txt_literal_service_like_sequences_are_not_decoded(self):
        raw = (
            "before\n"
            "\ue000LIT:after\n"
            "\ue000\ue000x\n"
            "\ue000PAGE:42\ue001\n"
            "[Страница 42]"
        ).encode("utf-8")
        extractor = TxtExtractor()
        doc = extractor.extract_document(raw)

        assert len(doc.blocks) == 1
        assert doc.blocks[0].text == raw.decode("utf-8")
        assert doc.blocks[0].text.count("\ue000") == 4
        chunks = chunk_text(doc, chunk_size=200, overlap=0)
        assert len(chunks) == 1
        assert chunks[0].page is None
        assert chunks[0].content == raw.decode("utf-8")

        plain = extractor.extract(raw)
        plain_chunks = chunk_text(plain, chunk_size=200, overlap=0)
        assert len(plain_chunks) == 1
        assert plain_chunks[0].page is None
        assert plain_chunks[0].content == raw.decode("utf-8")
        assert "\ue000LIT:after" in plain_chunks[0].content
        assert "\ue000\ue000x" in plain_chunks[0].content
        assert "\ue000PAGE:42\ue001" in plain_chunks[0].content
        assert "[Страница 42]" in plain_chunks[0].content

    def test_empty_txt_has_no_indexable_content(self):
        doc = TxtExtractor().extract_document(b" \n\t\r\n")
        assert doc.blocks == ()
        assert doc.has_indexable_content() is False
        assert TxtExtractor().extract(b"") == ""
        assert chunk_text(doc) == []


class TestDocxExtraction:
    def test_extracts_paragraph_boundaries_headings_and_nine_levels(self):
        doc = Document()
        doc.add_paragraph("Первый абзац.")
        doc.add_paragraph("Второй абзац.")
        title = doc.add_paragraph("Заголовок", style="Title")
        assert title is not None
        for level in range(1, 10):
            doc.add_heading(f"H{level}", level=level)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        paragraph_blocks = [b for b in result.blocks if b.kind == "paragraph"]
        assert [b.text for b in paragraph_blocks[:2]] == [
            "Первый абзац.",
            "Второй абзац.",
        ]
        heading_levels = [b.level for b in result.blocks if b.kind == "heading"]
        assert heading_levels[:10] == [1, 1, 2, 3, 4, 5, 6, 7, 8, 9]

        text = DocxExtractor().extract(_docx_bytes(doc))
        assert "Первый абзац.\n\nВторой абзац." in text
        assert "# Заголовок" in text
        assert "####### H7" in text
        assert "######### H9" in text
        h7_chunk = next(
            c
            for c in chunk_text(result, chunk_size=100, overlap=0)
            if "H7" in c.content
        )
        assert h7_chunk.heading == "H7"
        assert h7_chunk.section is not None
        assert "####### H7" in h7_chunk.content

    def test_detects_custom_heading_style_and_outline_level(self):
        doc = Document()
        custom = doc.styles.add_style("My Section Heading", WD_STYLE_TYPE.PARAGRAPH)
        custom.base_style = doc.styles["Heading 2"]
        doc.add_paragraph("Custom heading", style="My Section Heading")
        outline_style = doc.styles.add_style("Outline Level 3", WD_STYLE_TYPE.PARAGRAPH)
        ppr = outline_style.element.get_or_add_pPr()
        outline = OxmlElement("w:outlineLvl")
        outline.set(qn("w:val"), "2")
        ppr.append(outline)
        doc.add_paragraph("Outline heading", style="Outline Level 3")
        direct_outline = doc.add_paragraph("Direct outline heading")
        ppr_direct = direct_outline._p.get_or_add_pPr()
        outline_direct = OxmlElement("w:outlineLvl")
        outline_direct.set(qn("w:val"), "3")
        ppr_direct.append(outline_direct)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        headings = {b.text: b.level for b in result.blocks if b.kind == "heading"}
        assert headings["Custom heading"] == 2
        assert headings["Outline heading"] == 3
        assert headings["Direct outline heading"] == 4

    def test_multiline_heading_text_is_preserved(self):
        doc = Document()
        para = doc.add_paragraph(style="Heading 1")
        para.add_run("Первая часть")
        para.add_run().add_break()
        para.add_run("Вторая часть")

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        heading = next(b for b in result.blocks if b.kind == "heading")
        assert heading.level == 1
        assert "Первая часть" in heading.text
        assert "Вторая часть" in heading.text

    def test_real_word_lists_preserve_nesting_markers_and_order(self):
        doc = Document()
        _add_numbering(doc.add_paragraph("first"), num_id=5, ilvl=0)
        _add_numbering(doc.add_paragraph("second"), num_id=5, ilvl=0)
        _add_numbering(doc.add_paragraph("nested"), num_id=1, ilvl=1)
        doc.add_paragraph("styled bullet", style="List Bullet")
        doc.add_paragraph("styled nested", style="List Bullet 2")
        doc.add_paragraph("styled number", style="List Number")

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_blocks = [b for b in result.blocks if b.kind == "list"]
        assert len(list_blocks) == 1
        lines = list_blocks[0].text.splitlines()
        assert lines[0] == "1. first"
        assert lines[1] == "2. second"
        assert lines[2] == "  - nested"
        assert "styled bullet" in lines[3] and lines[3].startswith("- ")
        assert lines[4].startswith("  - ") and "styled nested" in lines[4]
        assert "styled number" in lines[5]
        assert lines[5].split()[0].endswith(".")

        chunks = chunk_text(result, chunk_size=200, overlap=0)
        assert len(chunks) == 1
        assert "  - nested" in chunks[0].content

    def test_numbering_restarts_for_distinct_num_ids(self):
        doc = Document()
        _register_custom_numbering(doc, num_id=101, abstract_id=201)
        _register_custom_numbering(doc, num_id=102, abstract_id=202)
        for text, num_id in (
            ("One", 101),
            ("Two", 101),
            ("New one", 102),
            ("New two", 102),
        ):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=num_id)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == [
            "1. One",
            "2. Two",
            "1. New one",
            "2. New two",
        ]

    def test_numbering_honors_lvl_override_start_override(self):
        doc = Document()
        _register_custom_numbering(doc, num_id=103, abstract_id=203, start_override=5)
        for text in ("Alpha", "Beta"):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=103)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == ["5. Alpha", "6. Beta"]

    @pytest.mark.parametrize(
        ("fmt", "expected"),
        [
            ("lowerLetter", ["a. One", "b. Two", "c. Three"]),
            ("upperLetter", ["A. One", "B. Two", "C. Three"]),
            ("lowerRoman", ["i. One", "ii. Two", "iii. Three"]),
            ("upperRoman", ["I. One", "II. Two", "III. Three"]),
        ],
    )
    def test_numbering_formats_letters_and_roman(self, fmt, expected):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=110,
            abstract_id=210,
            levels={0: (fmt, 1, "%1.")},
        )
        for text in ("One", "Two", "Three"):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=110)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == expected

    def test_numbering_multilevel_lvl_text_and_restart(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=111,
            abstract_id=211,
            levels={
                0: ("decimal", 1, "%1."),
                1: ("lowerLetter", 1, "%1.%2)"),
            },
        )
        for text, level in (
            ("Chapter One", 0),
            ("First", 1),
            ("Second", 1),
            ("Chapter Two", 0),
            ("Third", 1),
        ):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=111, ilvl=level)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == [
            "1. Chapter One",
            "  1.a) First",
            "  1.b) Second",
            "2. Chapter Two",
            "  2.a) Third",
        ]

    def test_numbering_start_values_with_formats_and_override(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=112,
            abstract_id=212,
            levels={0: ("lowerRoman", 4, "%1)")},
        )
        _register_custom_numbering(
            doc,
            num_id=113,
            abstract_id=213,
            levels={0: ("upperLetter", 1, "%1.")},
            start_override=3,
        )
        for text, num_id in (
            ("Four", 112),
            ("Five", 112),
            ("Cee", 113),
            ("Dee", 113),
        ):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=num_id)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == [
            "iv) Four",
            "v) Five",
            "C. Cee",
            "D. Dee",
        ]

    def test_numbering_start_zero_is_preserved(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=114,
            abstract_id=214,
            levels={0: ("decimal", 0, "%1.")},
        )
        for text in ("Zero", "One", "Two"):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=114)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == ["0. Zero", "1. One", "2. Two"]

    def test_numbering_lvl_restart_zero_keeps_nested_counter(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=115,
            abstract_id=215,
            levels={
                0: ("decimal", 0, "%1."),
                1: ("decimal", 1, "%1.%2)"),
            },
            lvl_restarts={1: 0},
        )
        for text, level in (
            ("L0-1", 0),
            ("Inner1", 1),
            ("L0-2", 0),
            ("Inner2", 1),
        ):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=115, ilvl=level)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == [
            "0. L0-1",
            "  0.1) Inner1",
            "1. L0-2",
            "  1.2) Inner2",
        ]

    def test_numbering_lvl_override_with_nested_level_definition(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=117,
            abstract_id=217,
            levels={0: ("decimal", 1, "%1.")},
        )
        numbering = doc.part.numbering_part.element
        num_element = next(
            num
            for num in numbering.findall(qn("w:num"))
            if num.get(qn("w:numId")) == "117"
        )
        override = OxmlElement("w:lvlOverride")
        override.set(qn("w:ilvl"), "0")
        override_lvl = OxmlElement("w:lvl")
        override_lvl.set(qn("w:ilvl"), "0")
        fmt = OxmlElement("w:numFmt")
        fmt.set(qn("w:val"), "upperRoman")
        override_lvl.append(fmt)
        lvl_text = OxmlElement("w:lvlText")
        lvl_text.set(qn("w:val"), "%1)")
        override_lvl.append(lvl_text)
        override.append(override_lvl)
        start_override = OxmlElement("w:startOverride")
        start_override.set(qn("w:val"), "2")
        override.append(start_override)
        num_element.append(override)

        for text in ("One", "Two"):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=117)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == ["II) One", "III) Two"]

    def test_numbering_missing_level_uses_synthesized_format(self):
        doc = Document()
        _register_custom_numbering(
            doc,
            num_id=116,
            abstract_id=216,
            levels={0: ("lowerRoman", 1, "%1.")},
        )
        for text in ("Nested one", "Nested two"):
            paragraph = doc.add_paragraph(text)
            _add_numbering(paragraph, num_id=116, ilvl=1)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        list_block = next(b for b in result.blocks if b.kind == "list")
        assert list_block.text.splitlines() == [
            "  i. Nested one",
            "  ii. Nested two",
        ]

    def test_table_edges_single_column_empty_multiline_pipe_and_adjacent(self):
        doc = Document()
        single = doc.add_table(rows=1, cols=1)
        single.cell(0, 0).text = "Only"
        empty_cells = doc.add_table(rows=1, cols=3)
        empty_cells.cell(0, 0).text = ""
        empty_cells.cell(0, 1).text = "mid"
        empty_cells.cell(0, 2).text = ""
        multiline = doc.add_table(rows=1, cols=2)
        multiline.cell(0, 0).text = "line1\nline2"
        multiline.cell(0, 1).text = "a | b"
        adjacent_one = doc.add_table(rows=1, cols=2)
        adjacent_one.cell(0, 0).text = "T1"
        adjacent_one.cell(0, 1).text = "A"
        adjacent_two = doc.add_table(rows=1, cols=2)
        adjacent_two.cell(0, 0).text = "T2"
        adjacent_two.cell(0, 1).text = "B"

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        tables = [b for b in result.blocks if b.kind == "table"]
        assert len(tables) == 5
        assert tables[0].rows == (("Only",),)
        assert tables[1].rows == (("", "mid", ""),)
        assert tables[2].rows[0][0] == "line1\nline2"
        assert tables[2].rows[0][1] == "a | b"
        assert tables[3].rows == (("T1", "A"),)
        assert tables[4].rows == (("T2", "B"),)

        text = DocxExtractor().extract(_docx_bytes(doc))
        assert "| Only |" in text
        assert "|  | mid |  |" in text
        assert "line1" in text and "line2" in text
        assert "a | b" in text
        assert '| "line1\\nline2" | "a | b" |' in text

        # Соседние таблицы не смешиваются в один чанк.
        chunks = chunk_text(result, chunk_size=200, overlap=0)
        t1_chunks = [c for c in chunks if "| T1 | A |" in c.content]
        t2_chunks = [c for c in chunks if "| T2 | B |" in c.content]
        assert t1_chunks and t2_chunks
        assert all("T2" not in c.content for c in t1_chunks)
        assert all("T1" not in c.content for c in t2_chunks)

        # Каждая строка таблицы с pipe/переносом остаётся одной строкой.
        multi_chunk = next(c for c in chunks if "a | b" in c.content)
        assert multi_chunk.content == '| "line1\\nline2" | "a | b" |'

    def test_merged_cells_do_not_duplicate_content(self):
        doc = Document()
        table = doc.add_table(rows=2, cols=2)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "Merged"
        table.cell(1, 0).text = "C"
        table.cell(1, 1).text = "D"

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert len(table_block.rows) == 2
        flattened = [cell for row in table_block.rows for cell in row]
        assert sum(cell.count("Merged") for cell in flattened) == 1
        assert "C" in flattened and "D" in flattened

    def test_vertical_merge_from_xml_does_not_duplicate_merged_cell(self):
        doc = Document()
        table = doc.add_table(rows=3, cols=3)
        table.cell(0, 0).text = "Merged"
        table.cell(0, 1).text = "R0C1"
        table.cell(0, 2).text = "R0C2"
        table.cell(0, 0).merge(table.cell(1, 0))
        table.cell(1, 1).text = "R1C1"
        table.cell(1, 2).text = "R1C2"
        table.cell(2, 0).text = "R2C0"
        table.cell(2, 1).text = "R2C1"
        table.cell(2, 2).text = "R2C2"

        # Документ проходит через save/load, как обычный загруженный DOCX.
        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert table_block.rows == (
            ("Merged", "R0C1", "R0C2"),
            ("", "R1C1", "R1C2"),
            ("R2C0", "R2C1", "R2C2"),
        )
        assert table_block.header_rows == 0
        text = DocxExtractor().extract(_docx_bytes(doc))
        assert text.count("Merged") == 1

    def test_table_without_tbl_header_does_not_repeat_first_data_row(self):
        doc = Document()
        table = doc.add_table(rows=21, cols=2)
        for index in range(21):
            table.cell(index, 0).text = f"r{index}"
            table.cell(index, 1).text = f"v{index}"

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert table_block.header_rows == 0
        chunks = chunk_text(result, chunk_size=35, overlap=0)
        assert len(chunks) > 1
        combined = "\n".join(chunk.content for chunk in chunks)
        assert combined.count("| r0 | v0 |") == 1
        for index in range(21):
            assert combined.count(f"| r{index} | v{index} |") == 1

    def test_large_docx_table_split_repeats_header_and_keeps_rows(self):
        doc = Document()
        table = doc.add_table(rows=21, cols=2)
        table.cell(0, 0).text = "H1"
        table.cell(0, 1).text = "H2"
        _mark_row_header(table.rows[0])
        for index in range(1, 21):
            table.cell(index, 0).text = f"r{index}"
            table.cell(index, 1).text = f"v{index}"

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert table_block.header_rows == 1
        chunks = chunk_text(result, chunk_size=35, overlap=0)
        assert len(chunks) > 1
        assert all("| H1 | H2 |" in chunk.content for chunk in chunks)
        for chunk in chunks:
            assert chunk.token_count <= 35
            for line in chunk.content.splitlines():
                if line.startswith("| r"):
                    assert line.startswith("| r") and " | v" in line

    def test_docx_table_header_survives_plain_text_extract_roundtrip(self):
        doc = Document()
        table = doc.add_table(rows=21, cols=2)
        table.cell(0, 0).text = "H1"
        table.cell(0, 1).text = "H2"
        _mark_row_header(table.rows[0])
        for index in range(1, 21):
            table.cell(index, 0).text = f"r{index}"
            table.cell(index, 1).text = f"v{index}"

        plain = DocxExtractor().extract(_docx_bytes(doc))
        assert "\ue000TABLE_HEADER:1\ue001" in plain
        chunks = chunk_text(plain, chunk_size=35, overlap=0)
        assert len(chunks) > 1
        assert all("| H1 | H2 |" in chunk.content for chunk in chunks)
        assert all("TABLE_HEADER" not in chunk.content for chunk in chunks)
        combined = "\n".join(chunk.content for chunk in chunks)
        assert "| --- |" not in combined
        for index in range(1, 21):
            assert combined.count(f"| r{index} | v{index} |") == 1

    def test_docx_no_header_table_does_not_repeat_first_row_in_plain_cycle(self):
        doc = Document()
        table = doc.add_table(rows=21, cols=2)
        for index in range(21):
            table.cell(index, 0).text = f"r{index}"
            table.cell(index, 1).text = f"v{index}"

        plain = DocxExtractor().extract(_docx_bytes(doc))
        assert "TABLE_HEADER" not in plain
        chunks = chunk_text(plain, chunk_size=35, overlap=0)
        assert len(chunks) > 1
        combined = "\n".join(chunk.content for chunk in chunks)
        for index in range(21):
            assert combined.count(f"| r{index} | v{index} |") == 1

    def test_nested_table_only_cell_is_extracted_with_merges(self):
        doc = Document()
        outer = doc.add_table(rows=1, cols=1)
        cell = outer.cell(0, 0)
        cell.paragraphs[0].text = ""
        inner = cell.add_table(rows=2, cols=2)
        merged = inner.cell(0, 0).merge(inner.cell(0, 1))
        merged.text = "Inner merged"
        inner.cell(1, 0).text = "Inner C"
        inner.cell(1, 1).text = "Inner D"

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        outer_cell = table_block.rows[0][0]
        assert "Inner merged" in outer_cell
        assert outer_cell.count("Inner merged") == 1
        assert "Inner C" in outer_cell and "Inner D" in outer_cell

        chunks = chunk_text(result, chunk_size=200, overlap=0)
        assert chunks
        combined = chunks[0].content
        assert "Inner merged" in combined
        assert "Inner C" in combined and "Inner D" in combined

    def test_nested_table_preserves_order_with_paragraphs(self):
        doc = Document()
        outer = doc.add_table(rows=1, cols=1)
        cell = outer.cell(0, 0)
        cell.text = "Before"
        inner = cell.add_table(rows=1, cols=2)
        inner.cell(0, 0).text = "Inner A"
        inner.cell(0, 1).text = "Inner B"
        cell.add_paragraph("After")

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        outer_cell = table_block.rows[0][0]
        assert (
            outer_cell.index("Before")
            < outer_cell.index("Inner A")
            < outer_cell.index("Inner B")
            < outer_cell.index("After")
        )

        plain = DocxExtractor().extract(_docx_bytes(doc))
        chunks = chunk_text(plain, chunk_size=200, overlap=0)
        assert chunks
        assert all(
            text in chunks[0].content
            for text in ("Before", "Inner A", "Inner B", "After")
        )

    def test_grid_before_and_after_place_cells_in_logical_columns(self):
        doc = Document()
        table = doc.add_table(rows=2, cols=5)
        for column in range(5):
            table.cell(0, column).text = f"R0C{column}"
            table.cell(1, column).text = f"R1C{column}"
        _remove_row_cells(table.rows[1], [0, 3, 4])
        _set_row_grid(table.rows[1], before=1, after=2)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert table_block.rows == (
            ("R0C0", "R0C1", "R0C2", "R0C3", "R0C4"),
            ("", "R1C1", "R1C2", "", ""),
        )

    def test_grid_before_after_with_horizontal_and_vertical_merges(self):
        doc = Document()
        table = doc.add_table(rows=2, cols=4)
        for column in range(4):
            table.cell(0, column).text = f"R0C{column}"
            table.cell(1, column).text = f"R1C{column}"
        merged = table.cell(1, 1).merge(table.cell(1, 2))
        merged.text = "Span"
        row_tcs = len(table.rows[1]._tr.tc_lst)
        assert row_tcs == 3
        _remove_row_cells(table.rows[1], [0, row_tcs - 1])
        _set_row_grid(table.rows[1], before=1, after=1)

        result = DocxExtractor().extract_document(_docx_bytes(doc))
        table_block = next(b for b in result.blocks if b.kind == "table")
        assert table_block.rows == (
            ("R0C0", "R0C1", "R0C2", "R0C3"),
            ("", "Span", "", ""),
        )

        # Вертикальное объединение в сочетании с пропущенными краями строки.
        doc2 = Document()
        table2 = doc2.add_table(rows=2, cols=4)
        for column in range(4):
            table2.cell(0, column).text = f"R0C{column}"
            table2.cell(1, column).text = f"R1C{column}"
        vertical = table2.cell(0, 1).merge(table2.cell(1, 1))
        vertical.text = "Vertical"
        table2.cell(1, 0).text = "R1C0"
        table2.cell(1, 2).text = "R1C2"
        table2.cell(1, 3).text = "R1C3"
        _remove_row_cells(table2.rows[1], [0, 3])
        _set_row_grid(table2.rows[1], before=1, after=1)

        result2 = DocxExtractor().extract_document(_docx_bytes(doc2))
        table_block2 = next(b for b in result2.blocks if b.kind == "table")
        assert table_block2.rows == (
            ("R0C0", "Vertical", "R0C2", "R0C3"),
            ("", "", "R1C2", ""),
        )
        assert (
            sum(cell.count("Vertical") for row in table_block2.rows for cell in row)
            == 1
        )

    def test_docx_user_service_markers_and_special_lines_preserved(self):
        doc = Document()
        for value in [
            "[Страница 42]",
            "\ue000PAGE:1\ue001",
            "# not a heading",
            "- not a list",
            "| not | a table |",
        ]:
            doc.add_paragraph(value)

        extractor = DocxExtractor()
        raw = _docx_bytes(doc)
        structured = extractor.extract_document(raw)
        assert all(b.kind == "paragraph" for b in structured.blocks)
        assert all(b.page is None for b in structured.blocks)

        plain = extractor.extract(raw)
        chunks = chunk_text(plain, chunk_size=200, overlap=0)
        assert all(c.page is None for c in chunks)
        assert all(c.heading is None and c.section is None for c in chunks)
        combined = "\n".join(c.content for c in chunks)
        for value in [
            "[Страница 42]",
            "\ue000PAGE:1\ue001",
            "# not a heading",
            "- not a list",
            "| not | a table |",
        ]:
            assert value in combined

    def test_empty_docx_has_no_content(self):
        doc = Document()
        doc.add_paragraph("")
        result = DocxExtractor().extract_document(_docx_bytes(doc))
        assert result.blocks == ()
        assert result.has_indexable_content() is False


class TestPdfExtraction:
    def test_pdf_pages_text_and_page_markers_in_plain_representation(self):
        pdf = _make_pdf(["Текст первой", "Текст второй"], [])
        doc = _extract_pdf_document(pdf, ["Текст первой", "Текст второй"])
        assert [(b.page, b.kind, b.text) for b in doc.blocks] == [
            (1, "paragraph", "Текст первой"),
            (2, "paragraph", "Текст второй"),
        ]
        assert doc.has_indexable_content() is True
        assert doc.to_text() == "Текст первой\n\nТекст второй"
        plain = _extract_pdf_plain_text(pdf, ["Текст первой", "Текст второй"])
        assert "\ue000PAGE:1\ue001" in plain
        assert "\ue000PAGE:2\ue001" in plain
        assert "[Страница" not in plain
        chunks = chunk_text(plain, chunk_size=100, overlap=0)
        assert [c.page for c in chunks] == [1, 2]
        assert all("PAGE:" not in c.content for c in chunks)

    def test_pdf_outline_located_by_page_lines_multiple_bookmarks_nested(self):
        pdf = _make_pdf(
            ["Parent\nIntro text.\nChild\nChild details.", "Continues child section."],
            [
                ("Parent", 0, None),
                ("Child", 0, "Parent"),
                ("Missing bookmark", 1, "Parent"),
            ],
        )
        page_texts = [
            "Parent\nIntro text.\nChild\nChild details.",
            "Continues child section.",
        ]
        doc = _extract_pdf_document(pdf, page_texts)
        assert [(b.kind, b.text, b.level, b.page) for b in doc.blocks] == [
            ("heading", "Parent", 1, 1),
            ("paragraph", "Intro text.", None, 1),
            ("heading", "Child", 2, 1),
            ("paragraph", "Child details.", None, 1),
            ("paragraph", "Continues child section.", None, 2),
        ]
        assert "# Missing bookmark" not in doc.to_text()

        chunks = chunk_text(doc, chunk_size=100, overlap=0)
        child_chunk = next(c for c in chunks if "Child details." in c.content)
        assert child_chunk.page == 1
        assert child_chunk.section == "Parent > Child"
        assert child_chunk.heading == "Child"
        continuation = next(c for c in chunks if "Continues child" in c.content)
        assert continuation.page == 2
        assert continuation.section == "Parent > Child"
        assert continuation.heading == "Child"
        parent_chunk = next(c for c in chunks if "Intro text." in c.content)
        assert parent_chunk.section == "Parent"
        assert "Child details." not in parent_chunk.content

        plain = _extract_pdf_plain_text(pdf, page_texts)
        plain_chunks = chunk_text(plain, chunk_size=100, overlap=0)
        assert (
            next(c for c in plain_chunks if "Child details." in c.content).section
            == "Parent > Child"
        )
        assert next(c for c in plain_chunks if "Continues child" in c.content).page == 2

    def test_pdf_unmatched_or_ambiguous_outline_does_not_invent_section(self):
        pdf = _make_pdf(
            ["Повтор\nТекст.\nПовтор", "Страница два."],
            [("Повтор", 0, None), ("Нет в тексте", 1, None)],
        )
        page_texts = ["Повтор\nТекст.\nПовтор", "Страница два."]
        doc = _extract_pdf_document(pdf, page_texts)
        assert all(b.kind == "paragraph" for b in doc.blocks)
        assert all(b.level is None for b in doc.blocks)
        chunks = chunk_text(doc, chunk_size=100, overlap=0)
        assert all(c.section is None and c.heading is None for c in chunks)
        assert any(c.page == 2 for c in chunks)
        assert all("Нет в тексте" not in c.content for c in chunks)

    def test_pdf_user_marker_text_does_not_change_page_or_disappear(self):
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.add_blank_page(width=200, height=200)
        buf = BytesIO()
        writer.write(buf)
        pdf = buf.getvalue()
        page_texts = [
            "Первая страница",
            "Вторая страница\n[Страница 1]\n\ue000PAGE:9\ue001",
        ]
        doc = _extract_pdf_document(pdf, page_texts)
        assert all(block.page in {1, 2} for block in doc.blocks)
        paragraphs = [b for b in doc.blocks if b.kind == "paragraph"]
        assert any("[Страница 1]" in b.text for b in paragraphs)
        assert any("\ue000PAGE:9\ue001" in b.text for b in paragraphs)

        plain = _extract_pdf_plain_text(pdf, page_texts)
        chunks = chunk_text(plain, chunk_size=100, overlap=0)
        second = next(c for c in chunks if "Вторая страница" in c.content)
        assert second.page == 2
        assert "[Страница 1]" in second.content
        assert "\ue000PAGE:9\ue001" in second.content

    def test_pdf_without_text_or_only_bookmarks_is_not_indexable(self):
        pdf = _make_pdf(["", ""], [("Только закладка", 0, None)])
        doc = _extract_pdf_document(pdf, ["", ""])
        assert doc.blocks == ()
        assert doc.has_indexable_content() is False
        assert _extract_pdf_plain_text(pdf, ["", ""]) == ""
        assert chunk_text(doc) == []

    def test_pdf_empty_first_page_keeps_real_page_numbers(self):
        pdf = _make_pdf(["", "Текст на второй"], [])
        doc = _extract_pdf_document(pdf, ["", "Текст на второй"])
        assert len(doc.blocks) == 1
        assert doc.blocks[0].page == 2
        chunks = chunk_text(doc, chunk_size=100, overlap=0)
        assert len(chunks) == 1
        assert chunks[0].page == 2

    def test_real_pdf_fixture_outline_layout_metadata_without_mocks(self):
        pdf = _pdf_fixture("outline_layout.pdf")
        doc = PdfExtractor().extract_document(pdf)
        assert [
            (block.kind, block.text, block.level, block.page) for block in doc.blocks
        ] == [
            ("heading", "Introduction", 1, 1),
            ("paragraph", "First page body.", None, 1),
            ("heading", "Details", 2, 1),
            ("paragraph", "Details body.", None, 1),
            ("paragraph", "Continues on second page.", None, 2),
            ("heading", "Later Section", 1, 2),
            ("paragraph", "Later body.", None, 2),
        ]
        chunks = chunk_text(doc, chunk_size=100, overlap=0)
        by_content = {chunk.content.splitlines()[-1]: chunk for chunk in chunks}
        assert by_content["First page body."].page == 1
        assert by_content["First page body."].section == "Introduction"
        assert by_content["First page body."].heading == "Introduction"
        assert by_content["Details body."].page == 1
        assert by_content["Details body."].section == "Introduction > Details"
        assert by_content["Details body."].heading == "Details"
        continuation = by_content["Continues on second page."]
        assert continuation.page == 2
        assert continuation.section == "Introduction > Details"
        assert continuation.heading == "Details"
        later = by_content["Later body."]
        assert later.page == 2
        assert later.section == "Later Section"
        assert later.heading == "Later Section"
        assert all("Missing Bookmark" not in chunk.content for chunk in chunks)

        # Плоское extract() представление также сохраняет страницы/разделы.
        plain = PdfExtractor().extract(pdf)
        plain_chunks = chunk_text(plain, chunk_size=100, overlap=0)
        assert [(c.page, c.section, c.heading, c.content) for c in plain_chunks] == [
            (c.page, c.section, c.heading, c.content) for c in chunks
        ]

    @pytest.mark.parametrize("name", ["empty.pdf", "bookmarks_only.pdf"])
    def test_real_pdf_fixtures_without_text_are_not_indexable(self, name):
        pdf = _pdf_fixture(name)
        doc = PdfExtractor().extract_document(pdf)
        assert doc.blocks == ()
        assert doc.has_indexable_content() is False
        assert PdfExtractor().extract(pdf) == ""
        assert chunk_text(doc) == []

    def test_real_pdf_fixture_blank_first_page_keeps_second_page_number(self):
        pdf = _pdf_fixture("second_page_text.pdf")
        doc = PdfExtractor().extract_document(pdf)
        assert [(b.text, b.page) for b in doc.blocks] == [("Second page text.", 2)]
        chunks = chunk_text(doc, chunk_size=100, overlap=0)
        assert len(chunks) == 1
        assert chunks[0].page == 2
        plain_chunks = chunk_text(
            PdfExtractor().extract(pdf), chunk_size=100, overlap=0
        )
        assert [c.page for c in plain_chunks] == [2]


class TestDocumentSerialization:
    def test_structured_roundtrip_preserves_pages_levels_lists_tables_unicode(self):
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(kind="heading", text="Раздел \u200d 1", level=3, page=2),
                ExtractedBlock(
                    kind="paragraph",
                    text="Текст с \ue000PAGE:1\ue001 и \u200c маркером",
                    page=2,
                ),
                ExtractedBlock(kind="list", text="- a\n  - nested", page=2),
                ExtractedBlock(
                    kind="table",
                    rows=(("h1", "h2"), ("a | b", "line1\nline2"), ("", "")),
                    header_rows=1,
                    page=3,
                ),
            )
        )
        raw = serialize_extracted_document(doc)
        restored = deserialize_extracted_document(raw)
        assert restored == doc
        assert deserialize_extracted_document("legacy plain text") is None
        with pytest.raises(ValueError, match="Повреждённый"):
            deserialize_extracted_document(
                '{"format": "knowledge-extraction-v1", "blocks": [{"kind": "unknown"}]}'
            )
        with pytest.raises(ValueError, match="Повреждённый"):
            deserialize_extracted_document(
                '{"format": "knowledge-extraction-v1", "blocks": [{"kind": "paragraph", "text": 123}]}'
            )

        preview = restored.to_text()
        assert preview.startswith("### Раздел \u200d 1")
        assert "\ue000PAGE:2\ue001" not in preview
        assert "\ue000PAGE:3\ue001" not in preview
        # Пользовательский текст с PUA-последовательностью не теряется.
        assert "Текст с \ue000PAGE:1\ue001 и \u200c маркером" in preview
        assert "line1" in preview and "line2" in preview
        with_page_markers = restored.to_text(include_page_markers=True)
        assert "\ue000PAGE:2\ue001" in with_page_markers
        assert "\ue000PAGE:3\ue001" in with_page_markers

    def test_plain_text_renderer_escapes_markers_and_structural_lines(self):
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(
                    kind="paragraph", text="# literal\n- literal\n| literal |"
                ),
            )
        )
        rendered = doc.to_text(escape_for_reparse=True)
        parsed = parse_plain_text_blocks(rendered, allow_page_markers=True)
        assert len(parsed) == 1
        assert parsed[0].kind == "paragraph"
        assert parsed[0].text == "# literal\n- literal\n| literal |"

    def test_preview_hides_page_markers(self):
        doc = ExtractedDocument(
            blocks=(
                ExtractedBlock(kind="paragraph", text="Первая", page=1),
                ExtractedBlock(kind="paragraph", text="Вторая", page=2),
            )
        )
        assert doc.to_text(include_page_markers=True) == (
            "\ue000PAGE:1\ue001\n\nПервая\n\n\ue000PAGE:2\ue001\n\nВторая"
        )
        assert doc.to_text() == "Первая\n\nВторая"
