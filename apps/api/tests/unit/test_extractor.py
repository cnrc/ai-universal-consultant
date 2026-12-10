from io import BytesIO
from unittest.mock import patch

from docx import Document
from pypdf import PdfWriter
from pypdf._page import PageObject

from app.tasks.extractor import (
    DocxExtractor,
    PdfExtractor,
    TxtExtractor,
    get_parser_version,
)


def test_get_parser_version_is_stable_sha256_hex():
    v1 = get_parser_version()
    v2 = get_parser_version()

    assert v1 == v2
    assert len(v1) == 64
    assert all(c in "0123456789abcdef" for c in v1)


def test_txt_extract_normalizes_text():
    raw = "\ufeffПервый  строка\r\n\r\n\r\n" "Вторая\u00ad строка\u00a0с\u0001ontrol\n"

    result = TxtExtractor().extract(raw.encode("utf-8"))

    assert result == "Первый строка\n\nВторая строка с ontrol"


def test_docx_extract_keeps_headings_and_tables():
    doc = Document()
    doc.add_heading("Введение", level=1)
    doc.add_paragraph("Основной  текст")
    doc.add_heading("Подраздел", level=2)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    doc.add_paragraph("Обзор", style="Title")
    buf = BytesIO()
    doc.save(buf)

    result = DocxExtractor().extract(buf.getvalue())

    assert "# Введение" in result
    assert "## Подраздел" in result
    assert "A | B" in result
    assert "# Обзор" in result
    assert "Основной текст" in result
    assert "\n\n\n" not in result


def test_pdf_extract_keeps_page_numbers_and_outline_headings():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    parent = writer.add_outline_item("Обзор", 0)
    writer.add_outline_item("Детали", 1, parent=parent)
    buf = BytesIO()
    writer.write(buf)

    with patch.object(
        PageObject, "extract_text", side_effect=["Первая страница", "Вторая страница"]
    ):
        result = PdfExtractor().extract(buf.getvalue())

    assert "[Страница 1]" in result
    assert "# Обзор" in result
    assert "Первая страница" in result
    assert "[Страница 2]" in result
    assert "## Детали" in result
    assert "Вторая страница" in result
    assert result.index("# Обзор") < result.index("[Страница 2]")


def test_pdf_extract_without_outline_keeps_only_page_numbers():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = BytesIO()
    writer.write(buf)

    with patch.object(PageObject, "extract_text", return_value="Текст страницы"):
        result = PdfExtractor().extract(buf.getvalue())

    assert result == "[Страница 1]\nТекст страницы"
