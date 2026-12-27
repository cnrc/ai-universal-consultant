from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import Any, final, override

from app.tasks import document_blocks
from app.tasks.document_blocks import (
    ExtractedBlock,
    ExtractedDocument,
    parse_plain_text_blocks,
)

logger = logging.getLogger(__name__)

_LINE_BREAKS = re.compile(r"\r\n?")
_PAGE_BREAKS = re.compile(r"[\f\u2029]")
_LINE_SEPARATORS = re.compile(r"[\v\u0085\u2028]")
_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")
# Нормализуем только ASCII-пробелы и табы; U+00A0, U+202F, U+2000–U+200A
# и другие пробельные Unicode-символы могут быть значимой частью текста.
_HORIZONTAL_WS = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_LEADING_BLANK_LINES = re.compile(r"^(?:[ \t]*\n)+")
_TRAILING_BLANK_LINES = re.compile(r"(?:\n[ \t]*)+$")
_DOCX_HEADING_STYLE_ID = re.compile(r"^Heading(\d+)$")
_DOCX_HEADING_STYLE_NAME = re.compile(r"(?i)^heading[ \t]*(\d+)$")
_DOCX_LIST_STYLE_NAME = re.compile(r"(?i)list[ \t]*(bullet|number)")
_DOCX_LIST_STYLE_LEVEL = re.compile(
    r"(?i)(?:List[ \t]*(?:Bullet|Number)|ListBullet|ListNumber)[ \t]*([1-9])$"
)
_DOCX_TITLE_STYLE_ID = "Title"


class EmptyDocumentError(ValueError):
    """Документ не содержит извлекаемого пользовательского текста."""


def _normalize_text(text: str) -> str:
    """Безопасная нормализация извлечённого текста.

    Сохраняет значимые Unicode-символы (ZWJ/ZWNJ, направленные маркеры и
    т.п.) и ведущие отступы строк; нормализует только переводы строк,
    управляющие символы и лишние пустые строки.
    """
    if not text:
        return ""
    text = _LINE_BREAKS.sub("\n", text)
    text = _PAGE_BREAKS.sub("\n\n", text)
    text = _LINE_SEPARATORS.sub("\n", text)
    text = _CONTROLS.sub(" ", text)
    text = unicodedata.normalize("NFC", text)

    normalized_lines: list[str] = []
    for line in text.split("\n"):
        stripped_left = line.lstrip(" \t")
        if not stripped_left:
            normalized_lines.append("")
            continue
        leading = line[: len(line) - len(stripped_left)]
        rest = _HORIZONTAL_WS.sub(" ", stripped_left).rstrip(" \t")
        normalized_lines.append(leading + rest)
    text = "\n".join(normalized_lines)
    text = _BLANK_LINES.sub("\n\n", text)
    text = _LEADING_BLANK_LINES.sub("", text)
    text = _TRAILING_BLANK_LINES.sub("", text)
    return text


def _clamp_level(level: int | None) -> int:
    if level is None:
        return 1
    return min(9, max(1, int(level)))


def _normalize_page(page: int | None) -> int | None:
    if isinstance(page, int) and page > 0:
        return page
    return None


def _normalize_block(block: ExtractedBlock) -> ExtractedBlock | None:
    page = _normalize_page(block.page)
    if block.kind == "heading":
        raw = _normalize_text(block.text)
        title = " ".join(
            part.strip(" \t") for part in raw.splitlines() if part.strip(" \t")
        )
        if not title:
            return None
        return ExtractedBlock(
            kind="heading",
            text=title,
            level=_clamp_level(block.level),
            page=page,
        )
    if block.kind == "paragraph":
        text = _normalize_text(block.text)
        if not text.strip():
            return None
        return ExtractedBlock(kind="paragraph", text=text, page=page)
    if block.kind == "list":
        text = _normalize_text(block.text)
        if not text.strip():
            return None
        return ExtractedBlock(kind="list", text=text, page=page)
    if block.kind == "table":
        rows: list[tuple[str, ...]] = []
        for row in block.rows:
            cells = tuple(_normalize_text(cell) for cell in row)
            rows.append(cells)
        if not any(cell.strip() for row in rows for cell in row):
            return None
        return ExtractedBlock(
            kind="table",
            page=page,
            rows=tuple(rows),
            header_rows=min(max(block.header_rows, 0), len(rows)),
        )
    return None


def _normalize_blocks(blocks: list[ExtractedBlock]) -> tuple[ExtractedBlock, ...]:
    normalized: list[ExtractedBlock] = []
    for block in blocks:
        item = _normalize_block(block)
        if item is not None:
            normalized.append(item)
    return tuple(normalized)


class TextExtractor(ABC):
    @abstractmethod
    def _extract_blocks(self, content: bytes) -> list[ExtractedBlock]: ...

    @final
    def extract_document(self, content: bytes) -> ExtractedDocument:
        """Извлечь структурированный документ с семантическими блоками."""
        return ExtractedDocument(
            blocks=_normalize_blocks(self._extract_blocks(content))
        )

    @final
    def extract(self, content: bytes) -> str:
        """Обратно совместимое текстовое представление извлечённого документа.

        Структурные метаданные передаются в chunker через однозначно
        экранированные PUA-маркеры; для предпросмотра пользователю используйте
        ``extract_document(...).to_text()``.
        """
        return self.extract_document(content).to_text(
            include_page_markers=True, escape_for_reparse=True
        )


class TxtExtractor(TextExtractor):
    @override
    def _extract_blocks(self, content: bytes) -> list[ExtractedBlock]:
        decoded = content.decode("utf-8-sig", errors="replace")
        normalized = _normalize_text(decoded)
        # В TXT нет страниц и служебного экранирования: PUA-последовательности
        # (включая LIT-префиксы и удвоенные маркеры) — пользовательский текст.
        return parse_plain_text_blocks(
            normalized,
            allow_page_markers=False,
            interpret_service_markers=False,
        )


@dataclass(frozen=True, slots=True)
class _PdfOutlineEntry:
    level: int
    title: str
    page: int


def _iter_pdf_outline(items: list[Any], level: int = 1) -> list[tuple[int, str, Any]]:
    entries: list[tuple[int, str, Any]] = []
    for item in items:
        if isinstance(item, list):
            entries.extend(_iter_pdf_outline(item, level + 1))
            continue
        title = getattr(item, "title", None)
        if isinstance(title, str) and title.strip():
            entries.append((level, title.strip(), item))
    return entries


def _pdf_outline_entries(reader: Any) -> list[_PdfOutlineEntry]:
    try:
        outline = reader.outline
    except Exception:
        logger.debug("Не удалось прочитать outline PDF", exc_info=True)
        return []
    if not outline or not isinstance(outline, list):
        return []
    page_count = len(reader.pages)
    entries: list[_PdfOutlineEntry] = []
    for level, title, dest in _iter_pdf_outline(outline):
        try:
            page_index = reader.get_destination_page_number(dest)
        except Exception:
            logger.debug("Не удалось определить страницу закладки PDF", exc_info=True)
            continue
        if not isinstance(page_index, int) or not (0 <= page_index < page_count):
            continue
        entries.append(
            _PdfOutlineEntry(
                level=_clamp_level(level),
                title=title,
                page=page_index + 1,
            )
        )
    return entries


def _match_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def _locate_pdf_headings(
    lines: list[str], entries: list[_PdfOutlineEntry]
) -> dict[int, tuple[int, str]]:
    """Сопоставить outline-закладки с реальными строками страницы.

    Закладка применяется только если её заголовок однозначно найден в тексте
    страницы отдельной строкой.  Это позволяет определить расположение
    заголовка внутри страницы и не присваивать всему тексту страницы
    последний bookmark, если его положение недостоверно.
    """
    matches: dict[int, tuple[int, str]] = {}
    used_lines: set[int] = set()
    last_line = -1
    normalized_lines = [_match_key(line) for line in lines]
    for entry in entries:
        key = _match_key(entry.title)
        if not key:
            continue
        candidates = [
            index for index, line_key in enumerate(normalized_lines) if line_key == key
        ]
        if len(candidates) != 1:
            # 0 — заголовок отсутствует в тексте; >1 — неоднозначное
            # расположение. В обоих случаях метаданные раздела не выдумываем.
            continue
        line_index = candidates[0]
        if line_index in used_lines or line_index < last_line:
            continue
        matches[line_index] = (entry.level, lines[line_index].strip())
        used_lines.add(line_index)
        last_line = line_index
    return matches


def _append_pdf_lines(
    lines: list[str], page: int, blocks: list[ExtractedBlock]
) -> None:
    current: list[str] = []
    for line in lines:
        if line.strip():
            current.append(line)
            continue
        if current:
            text = "\n".join(current).strip("\n")
            if text.strip():
                blocks.append(ExtractedBlock(kind="paragraph", text=text, page=page))
            current = []
    if current:
        text = "\n".join(current).strip("\n")
        if text.strip():
            blocks.append(ExtractedBlock(kind="paragraph", text=text, page=page))


def _build_pdf_page_blocks(
    lines: list[str],
    page: int,
    matches: dict[int, tuple[int, str]],
) -> list[ExtractedBlock]:
    blocks: list[ExtractedBlock] = []
    segment_start = 0
    for line_index in sorted(matches):
        _append_pdf_lines(lines[segment_start:line_index], page, blocks)
        level, title = matches[line_index]
        blocks.append(
            ExtractedBlock(kind="heading", text=title, level=level, page=page)
        )
        segment_start = line_index + 1
    _append_pdf_lines(lines[segment_start:], page, blocks)
    return blocks


class PdfExtractor(TextExtractor):
    @override
    def _extract_blocks(self, content: bytes) -> list[ExtractedBlock]:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        outline_entries = _pdf_outline_entries(reader)
        entries_by_page: dict[int, list[_PdfOutlineEntry]] = {}
        for entry in outline_entries:
            entries_by_page.setdefault(entry.page, []).append(entry)

        blocks: list[ExtractedBlock] = []
        for number, page in enumerate(reader.pages, 1):
            page_text = _normalize_text(page.extract_text() or "")
            if not page_text.strip():
                # Пустая страница не создаёт служебных блоков и не попадает
                # в содержимое/чанки.
                continue
            lines = page_text.split("\n")
            page_entries = entries_by_page.get(number, [])
            matches = _locate_pdf_headings(lines, page_entries)
            blocks.extend(_build_pdf_page_blocks(lines, number, matches))
        return blocks


def _docx_style_chain(style: Any) -> list[Any]:
    chain: list[Any] = []
    seen: set[int] = set()
    current = style
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = getattr(current, "base_style", None)
    return chain


def _xml_int_val(element: Any, qn: Any) -> int | None:
    if element is None:
        return None
    try:
        return int(element.get(qn("w:val")))
    except (TypeError, ValueError):
        return None


def _style_outline_level(style: Any, qn: Any) -> int | None:
    element = getattr(style, "element", None)
    if element is None:
        return None
    ppr = element.find(qn("w:pPr"))
    if ppr is None:
        return None
    outline = ppr.find(qn("w:outlineLvl"))
    if outline is None:
        return None
    value = _xml_int_val(outline, qn)
    if value is None or value >= 9:
        return None
    return _clamp_level(value + 1)


def _docx_heading_level(block: Any) -> int | None:
    from docx.oxml.ns import qn

    ppr = getattr(getattr(block, "_p", None), "pPr", None)
    if ppr is not None:
        outline = ppr.find(qn("w:outlineLvl"))
        if outline is not None:
            value = _xml_int_val(outline, qn)
            if value is not None:
                if value >= 9:
                    return None
                return _clamp_level(value + 1)

    for style in _docx_style_chain(getattr(block, "style", None)):
        style_id = getattr(style, "style_id", "") or ""
        name = getattr(style, "name", "") or ""
        match = _DOCX_HEADING_STYLE_ID.match(
            style_id
        ) or _DOCX_HEADING_STYLE_NAME.match(name)
        if match:
            return _clamp_level(int(match.group(1)))
        if style_id == _DOCX_TITLE_STYLE_ID or name.casefold() == "title":
            return 1
        outline_level = _style_outline_level(style, qn)
        if outline_level is not None:
            return outline_level
    return None


def _read_num_pr(num_pr: Any, qn: Any) -> tuple[int | None, int | None]:
    num_id_el = num_pr.find(qn("w:numId"))
    ilvl_el = num_pr.find(qn("w:ilvl"))
    return _xml_int_val(num_id_el, qn), _xml_int_val(ilvl_el, qn)


def _style_list_level(style_chain: list[Any]) -> int:
    for style in style_chain:
        for value in (
            getattr(style, "style_id", "") or "",
            getattr(style, "name", "") or "",
        ):
            match = _DOCX_LIST_STYLE_LEVEL.search(value)
            if match:
                return max(0, int(match.group(1)) - 1)
    return 0


@dataclass(frozen=True, slots=True)
class _DocxLevelSpec:
    fmt: str
    start: int
    lvl_text: str | None
    lvl_restart: int | None = None


def _docx_read_level_fields(
    level_element: Any, qn: Any
) -> tuple[str | None, int | None, str | None, int | None]:
    fmt_el = level_element.find(qn("w:numFmt"))
    start_el = level_element.find(qn("w:start"))
    lvl_text_el = level_element.find(qn("w:lvlText"))
    restart_el = level_element.find(qn("w:lvlRestart"))
    fmt = fmt_el.get(qn("w:val")) if fmt_el is not None else None
    if fmt is not None:
        fmt = fmt.casefold()
    start = _xml_int_val(start_el, qn) if start_el is not None else None
    lvl_text = lvl_text_el.get(qn("w:val")) if lvl_text_el is not None else None
    if lvl_text == "":
        lvl_text = None
    lvl_restart = _xml_int_val(restart_el, qn) if restart_el is not None else None
    if lvl_restart is not None and lvl_restart < 0:
        lvl_restart = None
    return (
        fmt,
        start if start is not None and start >= 0 else None,
        lvl_text,
        lvl_restart,
    )


def _docx_numbering_levels(doc: Any, num_id: int) -> dict[int, _DocxLevelSpec]:
    """Прочитать определения уровней нумерации для конкретного numId.

    Учитывает abstractNum, ``w:lvlOverride`` (включая вложенный ``w:lvl`` и
    ``w:startOverride``), форматы ``w:numFmt`` и шаблоны ``w:lvlText``.
    """
    from docx.oxml.ns import qn

    if num_id <= 0:
        return {}
    try:
        numbering = doc.part.numbering_part.element
    except Exception:  # noqa: BLE001 - numbering.xml может отсутствовать
        logger.debug("Не удалось прочитать numbering part DOCX")
        return {}

    num_element = None
    abstract_id: str | None = None
    for num in numbering.findall(qn("w:num")):
        if num.get(qn("w:numId")) != str(num_id):
            continue
        num_element = num
        abstract_el = num.find(qn("w:abstractNumId"))
        if abstract_el is not None:
            abstract_id = abstract_el.get(qn("w:val"))
        break
    if num_element is None or abstract_id is None:
        return {}

    abstract_specs: dict[int, _DocxLevelSpec] = {}
    for abstract in numbering.findall(qn("w:abstractNum")):
        if abstract.get(qn("w:abstractNumId")) != abstract_id:
            continue
        for lvl in abstract.findall(qn("w:lvl")):
            try:
                level = int(lvl.get(qn("w:ilvl")) or 0)
            except (TypeError, ValueError):
                level = 0
            fmt, start, lvl_text, lvl_restart = _docx_read_level_fields(lvl, qn)
            abstract_specs[max(0, level)] = _DocxLevelSpec(
                fmt=fmt or "decimal",
                start=start if start is not None else 1,
                lvl_text=lvl_text,
                lvl_restart=lvl_restart,
            )
        break

    specs = dict(abstract_specs)
    for lvl_override in num_element.findall(qn("w:lvlOverride")):
        try:
            level = int(lvl_override.get(qn("w:ilvl")) or 0)
        except (TypeError, ValueError):
            level = 0
        level = max(0, level)
        base = specs.get(level, _DocxLevelSpec("decimal", 1, None))
        override_lvl = lvl_override.find(qn("w:lvl"))
        fmt, start, lvl_text, lvl_restart = (
            base.fmt,
            base.start,
            base.lvl_text,
            base.lvl_restart,
        )
        if override_lvl is not None:
            o_fmt, o_start, o_lvl_text, o_restart = _docx_read_level_fields(
                override_lvl, qn
            )
            if o_fmt is not None:
                fmt = o_fmt
            if o_start is not None:
                start = o_start
            if o_lvl_text is not None:
                lvl_text = o_lvl_text
            if o_restart is not None:
                lvl_restart = o_restart
        start_override_el = lvl_override.find(qn("w:startOverride"))
        start_override = _xml_int_val(start_override_el, qn)
        if start_override is not None and start_override >= 0:
            start = start_override
        specs[level] = _DocxLevelSpec(
            fmt=fmt,
            start=start,
            lvl_text=lvl_text,
            lvl_restart=lvl_restart,
        )
    return specs


def _docx_alphabetic(value: int, *, upper: bool) -> str:
    if value <= 0:
        return str(value)
    index = value - 1
    letter = chr(ord("a") + index % 26)
    result = letter * (index // 26 + 1)
    return result.upper() if upper else result


def _docx_roman(value: int, *, upper: bool) -> str:
    if value <= 0 or value >= 4000:
        return str(value)
    values = (
        (1000, "m"),
        (900, "cm"),
        (500, "d"),
        (400, "cd"),
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    )
    remaining = value
    parts: list[str] = []
    for number, roman in values:
        count, remaining = divmod(remaining, number)
        if count:
            parts.append(roman * count)
    result = "".join(parts)
    return result.upper() if upper else result


def _format_numbering_value(value: int, fmt: str) -> str:
    normalized = fmt.casefold()
    if normalized == "lowerletter":
        return _docx_alphabetic(value, upper=False)
    if normalized == "upperletter":
        return _docx_alphabetic(value, upper=True)
    if normalized == "lowerroman":
        return _docx_roman(value, upper=False)
    if normalized == "upperroman":
        return _docx_roman(value, upper=True)
    if normalized == "decimalzero":
        return f"{value:02d}"
    return str(value)


@dataclass(frozen=True, slots=True)
class _DocxListInfo:
    num_id: int
    level: int
    ordered: bool
    start: int
    fmt: str = "decimal"
    lvl_text: str | None = None
    specs: dict[int, _DocxLevelSpec] = field(default_factory=dict)


def _docx_list_info(
    block: Any,
    doc: Any,
    style_chain: list[Any],
    numbering_cache: dict[int, dict[int, _DocxLevelSpec]],
) -> _DocxListInfo | None:
    from docx.oxml.ns import qn

    ppr = getattr(getattr(block, "_p", None), "pPr", None)
    direct_num_id: int | None = None
    direct_ilvl: int | None = None
    if ppr is not None:
        num_pr = ppr.find(qn("w:numPr"))
        if num_pr is not None:
            direct_num_id, direct_ilvl = _read_num_pr(num_pr, qn)
            if direct_num_id == 0:
                return None

    style_num_id: int | None = None
    style_ilvl: int | None = None
    for style in style_chain:
        element = getattr(style, "element", None)
        if element is None:
            continue
        s_ppr = element.find(qn("w:pPr"))
        if s_ppr is None:
            continue
        s_num_pr = s_ppr.find(qn("w:numPr"))
        if s_num_pr is None:
            continue
        s_num_id, s_ilvl = _read_num_pr(s_num_pr, qn)
        if style_num_id is None and s_num_id is not None:
            style_num_id = s_num_id
        if style_ilvl is None and s_ilvl is not None:
            style_ilvl = s_ilvl
        if style_num_id is not None:
            break

    num_id = direct_num_id if direct_num_id is not None else style_num_id
    if num_id == 0:
        return None
    ilvl = direct_ilvl if direct_ilvl is not None else style_ilvl

    list_style_kind: str | None = None
    for style in style_chain:
        for value in (
            getattr(style, "style_id", "") or "",
            getattr(style, "name", "") or "",
        ):
            match = _DOCX_LIST_STYLE_NAME.search(value)
            if match:
                list_style_kind = match.group(1).casefold()
                break
        if list_style_kind:
            break

    if num_id is None and list_style_kind is None:
        return None
    if num_id is None:
        # Стиль списка без явного numPr: сохраняем структуру по имени стиля.
        num_id = 0
    if ilvl is None:
        ilvl = _style_list_level(style_chain)
    level = max(0, min(8, ilvl))

    specs: dict[int, _DocxLevelSpec] = {}
    level_spec: _DocxLevelSpec | None = None
    if num_id > 0:
        if num_id not in numbering_cache:
            numbering_cache[num_id] = _docx_numbering_levels(doc, num_id)
        specs = numbering_cache[num_id]
        level_spec = specs.get(level)
        if level_spec is None and specs:
            base_spec = specs.get(0) or next(iter(specs.values()))
            level_spec = _DocxLevelSpec(
                fmt=base_spec.fmt,
                start=base_spec.start,
                lvl_text=None,
                lvl_restart=base_spec.lvl_restart,
            )

    if level_spec is not None:
        fmt = level_spec.fmt
        start = level_spec.start
        lvl_text = level_spec.lvl_text
        ordered = fmt.casefold() not in {"bullet", "none"}
    else:
        ordered = list_style_kind == "number"
        fmt = "decimal" if ordered else "bullet"
        start = 1
        lvl_text = None
    return _DocxListInfo(
        num_id=num_id,
        level=level,
        ordered=ordered,
        start=start,
        fmt=fmt,
        lvl_text=lvl_text,
        specs=specs,
    )


_LVL_PLACEHOLDER_RE = re.compile(r"%([1-9])")


def _docx_list_marker(info: _DocxListInfo, counters: dict[tuple[int, int], int]) -> str:
    for key in [
        key for key in counters if key[0] == info.num_id and key[1] > info.level
    ]:
        deeper_spec = info.specs.get(key[1])
        restart_limit = deeper_spec.lvl_restart if deeper_spec else None
        should_restart = restart_limit is None or (
            restart_limit > 0 and info.level < restart_limit
        )
        if should_restart:
            del counters[key]
    if not info.ordered:
        return "- "

    key = (info.num_id, info.level)
    number = counters.get(key, info.start - 1) + 1
    counters[key] = number
    template = info.lvl_text or f"%{info.level + 1}."

    def replace_placeholder(match: re.Match[str]) -> str:
        placeholder_level = int(match.group(1)) - 1
        placeholder_spec = info.specs.get(placeholder_level)
        if placeholder_level == info.level:
            return _format_numbering_value(number, info.fmt)
        placeholder_fmt = placeholder_spec.fmt if placeholder_spec else "decimal"
        other_key = (info.num_id, placeholder_level)
        if other_key in counters:
            value = counters[other_key]
        elif placeholder_spec is not None:
            value = placeholder_spec.start
        else:
            value = 1
        return _format_numbering_value(value, placeholder_fmt)

    rendered = _LVL_PLACEHOLDER_RE.sub(replace_placeholder, template)
    return rendered if rendered.endswith(" ") else f"{rendered} "


def _docx_cell_text(cell: Any) -> str:
    """Текст ячейки DOCX с сохранением порядка абзацев и вложенных таблиц."""
    from docx.table import Table

    parts: list[str] = []
    for item in cell.iter_inner_content():
        if isinstance(item, Table):
            nested_rows, _nested_header_rows = _docx_table_rows(item)
            if any(cell_text.strip() for row in nested_rows for cell_text in row):
                parts.extend("| " + " | ".join(row) + " |" for row in nested_rows)
            continue
        text = item.text or ""
        if text:
            parts.append(text)
    return "\n".join(parts)


def _docx_row_is_header(row: Any, qn: Any) -> bool:
    tr_pr = row._tr.trPr
    if tr_pr is None:
        return False
    header = tr_pr.find(qn("w:tblHeader"))
    if header is None:
        return False
    value = (header.get(qn("w:val")) or "true").casefold()
    return value not in {"0", "false", "off"}


def _docx_table_rows(table: Any) -> tuple[list[tuple[str, ...]], int]:
    """Извлечь строки таблицы с учётом gridSpan/vMerge и w:tblHeader.

    Объединённые ячейки дают пустые заполнители для занятых колонок/строк,
    содержимое не дублируется. Заголовком считаются только ведущие строки с
    явным ``w:tblHeader``; первая строка данных шапкой не объявляется.
    """
    from docx.oxml.ns import qn
    from docx.table import _Cell

    grid_cols = 0
    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        grid_cols = len(tbl_grid.gridCol_lst)
    rows: list[tuple[str, ...]] = []
    header_rows = 0
    leading_header = True
    for row in table.rows:
        is_header = _docx_row_is_header(row, qn)
        if leading_header and is_header:
            header_rows += 1
        else:
            leading_header = False
        tr_pr = row._tr.trPr
        grid_before = 0
        grid_after = 0
        if tr_pr is not None:
            grid_before = max(0, _xml_int_val(tr_pr.find(qn("w:gridBefore")), qn) or 0)
            grid_after = max(0, _xml_int_val(tr_pr.find(qn("w:gridAfter")), qn) or 0)
        cells_out: list[str] = [""] * grid_before
        for tc in row._tr.tc_lst:
            tc_pr = tc.tcPr
            span = 1
            vmerge_continue = False
            if tc_pr is not None:
                span_el = tc_pr.find(qn("w:gridSpan"))
                span = _xml_int_val(span_el, qn) or 1
                vmerge_el = tc_pr.find(qn("w:vMerge"))
                if vmerge_el is not None:
                    vmerge_val = vmerge_el.get(qn("w:val")) or "continue"
                    vmerge_continue = vmerge_val.casefold() == "continue"
            if vmerge_continue:
                cell_text = ""
            else:
                cell_text = _docx_cell_text(_Cell(tc, table))
            cells_out.append(cell_text)
            cells_out.extend([""] * (max(1, span) - 1))
        cells_out.extend([""] * grid_after)
        if grid_cols and len(cells_out) < grid_cols:
            cells_out.extend([""] * (grid_cols - len(cells_out)))
        rows.append(tuple(cells_out))
    return rows, header_rows


class DocxExtractor(TextExtractor):
    @override
    def _extract_blocks(self, content: bytes) -> list[ExtractedBlock]:
        from docx import Document
        from docx.table import Table

        blocks: list[ExtractedBlock] = []
        with io.BytesIO(content) as buf:
            doc = Document(buf)
            list_lines: list[str] = []
            list_counters: dict[tuple[int, int], int] = {}
            numbering_cache: dict[int, dict[int, _DocxLevelSpec]] = {}

            def flush_list() -> None:
                nonlocal list_lines
                if list_lines:
                    blocks.append(
                        ExtractedBlock(kind="list", text="\n".join(list_lines))
                    )
                    list_lines = []

            for item in doc.iter_inner_content():
                if isinstance(item, Table):
                    flush_list()
                    rows, header_rows = _docx_table_rows(item)
                    if any(cell.strip() for row in rows for cell in row):
                        blocks.append(
                            ExtractedBlock(
                                kind="table",
                                rows=tuple(rows),
                                header_rows=header_rows,
                            )
                        )
                    continue

                text = item.text or ""
                if not text.strip():
                    flush_list()
                    continue

                level = _docx_heading_level(item)
                if level is not None:
                    flush_list()
                    blocks.append(
                        ExtractedBlock(kind="heading", text=text, level=level)
                    )
                    continue

                style_chain = _docx_style_chain(getattr(item, "style", None))
                list_info = _docx_list_info(item, doc, style_chain, numbering_cache)
                if list_info is not None:
                    marker = _docx_list_marker(list_info, list_counters)
                    indent = "  " * list_info.level
                    lines = [
                        line
                        for line in text.replace("\r\n", "\n")
                        .replace("\r", "\n")
                        .split("\n")
                    ]
                    first = lines[0].strip() if lines else ""
                    list_lines.append(f"{indent}{marker}{first}")
                    for continuation in lines[1:]:
                        if continuation.strip():
                            list_lines.append(f"{indent}  {continuation.strip()}")
                    continue

                flush_list()
                blocks.append(ExtractedBlock(kind="paragraph", text=text))

            flush_list()
        return blocks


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
    """SHA-256 хеш реализации парсера: исходники модулей парсера + версии
    parse-зависимостей (pypdf, python-docx).

    Сохраняется в `KnowledgeDocument.parser_version` вместе с parsed
    artifact; артефакт переиспользуется в chunking только пока хеш
    совпадает с текущим (issue #72).
    """
    hasher = hashlib.sha256()
    hasher.update(Path(__file__).resolve().read_bytes())
    blocks_path = getattr(document_blocks, "__file__", None)
    if blocks_path:
        hasher.update(Path(blocks_path).resolve().read_bytes())
    for dist in _PARSE_DEPENDENCIES:
        try:
            hasher.update(f"{dist}=={dist_version(dist)}".encode())
        except PackageNotFoundError:
            hasher.update(f"{dist}==uninstalled".encode())
    return hasher.hexdigest()
