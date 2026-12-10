import hashlib
import io
import logging
import os
import re
import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import TYPE_CHECKING, final, override

if TYPE_CHECKING:
    from pypdf import PdfReader
    from pypdf.generic import Destination

logger = logging.getLogger(__name__)

_LINE_BREAKS = re.compile(r"\r\n?")
_PAGE_BREAKS = re.compile(r"[\f\u2029]")
_LINE_SEPARATORS = re.compile(r"[\v\u0085\u2028]")
_INVISIBLE = re.compile(r"[\u00ad\u180e\u200b-\u200f\u2060\ufeff]")
_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")
_HORIZONTAL_WS = re.compile(r"[^\S\n]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_PAGE_MARKER = "[Страница {number}]"
_DOCX_HEADING_STYLE = re.compile(r"^Heading([1-9])$")
_DOCX_TITLE_STYLE_ID = "Title"


def _normalize_text(text: str) -> str:
    """Приводит извлечённый текст к нормализованному виду"""
    if not text:
        return ""
    text = _LINE_BREAKS.sub("\n", text)
    text = _PAGE_BREAKS.sub("\n\n", text)
    text = _LINE_SEPARATORS.sub("\n", text)

    text = _INVISIBLE.sub("", text)

    text = _CONTROLS.sub(" ", text)

    text = unicodedata.normalize("NFC", text)

    text = _HORIZONTAL_WS.sub(" ", text)

    text = "\n".join(line.strip() for line in text.split("\n"))

    text = _BLANK_LINES.sub("\n\n", text)

    return text.strip()


class TextExtractor(ABC):
    @abstractmethod
    def _extract_raw(self, content: bytes) -> str: ...

    @final
    def extract(self, content: bytes) -> str:
        return _normalize_text(self._extract_raw(content))


class TxtExtractor(TextExtractor):
    @override
    def _extract_raw(self, content: bytes) -> str:
        return content.decode("utf-8-sig", errors="replace")


def _iter_pdf_outline(
    items: Sequence[object], level: int = 1
) -> Iterator[tuple[int, str, "Destination"]]:
    from pypdf.generic import Destination as RuntimeDestination

    for item in items:
        if isinstance(item, list):
            yield from _iter_pdf_outline(item, level + 1)
            continue
        if not isinstance(item, RuntimeDestination):
            continue
        title = item.title
        if not isinstance(title, str) or not title.strip():
            continue
        yield level, title.strip(), item


def _pdf_headings_by_page(reader: "PdfReader") -> dict[int, list[str]]:
    try:
        outline = reader.outline
    except Exception:
        logger.debug("Не удалось прочитать outline PDF", exc_info=True)
        return {}

    if not outline:
        return {}

    headings_by_page: dict[int, list[str]] = {}
    page_count = len(reader.pages)
    for level, title, dest in _iter_pdf_outline(outline):
        try:
            page_index = reader.get_destination_page_number(dest)
        except Exception:
            logger.debug(
                "Не удалось определить страницу для outline PDF", exc_info=True
            )
            continue
        if page_index is None or not (0 <= page_index < page_count):
            continue
        marker = f"{'#' * min(level, 6)} {title}"
        headings_by_page.setdefault(page_index + 1, []).append(marker)
    return headings_by_page


class PdfExtractor(TextExtractor):
    @override
    def _extract_raw(self, content: bytes) -> str:
        from pypdf import PdfReader

        text_parts: list[str] = []
        reader = PdfReader(io.BytesIO(content))
        headings_by_page = _pdf_headings_by_page(reader)
        for number, page in enumerate(reader.pages, 1):
            page_text = page.extract_text() or ""
            page_parts = [
                _PAGE_MARKER.format(number=number),
                *headings_by_page.get(number, []),
                page_text,
            ]
            text_parts.append("\n".join(part for part in page_parts if part).rstrip())
        return "\n\n".join(text_parts)


class DocxExtractor(TextExtractor):
    @override
    def _extract_raw(self, content: bytes) -> str:
        from docx import Document
        from docx.table import Table

        text_parts: list[str] = []
        with io.BytesIO(content) as buf:
            doc = Document(buf)
            for block in doc.iter_inner_content():
                if isinstance(block, Table):
                    for row in block.rows:
                        text_parts.append(" | ".join(cell.text for cell in row.cells))
                    continue

                style = block.style
                style_id = style.style_id if style is not None else ""
                match = _DOCX_HEADING_STYLE.match(style_id)
                text = block.text
                if text.strip() and (match or style_id == _DOCX_TITLE_STYLE_ID):
                    level = int(match.group(1)) if match else 1
                    text_parts.append(f"{'#' * min(level, 6)} {text.strip()}")
                else:
                    text_parts.append(text)
        return "\n".join(text_parts)


_EXTRACTOR_MAP: dict[str, type[TextExtractor]] = {
    ".txt": TxtExtractor,
    ".pdf": PdfExtractor,
    ".docx": DocxExtractor,
}


def get_extractor(file_name: str) -> TextExtractor:
    ext = os.path.splitext(file_name)[1].lower()
    cls = _EXTRACTOR_MAP.get(ext)
    if cls is None:
        raise ValueError(f"Неподдерживаемый формат файла: {ext}")
    return cls()


_PARSE_DEPENDENCIES = ("pypdf", "python-docx")


def get_parser_version() -> str:
    """SHA-256 хеш реализации парсера: исходник этого модуля + версии
    parse-зависимостей (pypdf, python-docx).

    Сохраняется в `KnowledgeDocument.parser_version` вместе с parsed
    artifact; артефакт переиспользуется в chunking только пока хеш
    совпадает с текущим (issue #72).
    """
    hasher = hashlib.sha256()
    hasher.update(Path(__file__).resolve().read_bytes())
    for dist in _PARSE_DEPENDENCIES:
        try:
            hasher.update(f"{dist}=={dist_version(dist)}".encode())
        except PackageNotFoundError:
            hasher.update(f"{dist}==uninstalled".encode())
    return hasher.hexdigest()
