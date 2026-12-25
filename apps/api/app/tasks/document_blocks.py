"""Структурированное представление извлечённого документа.

Единый формат между экстракторами, chunker'ом и хранилищем parsed-артефакта.

Структурные метаданные (номер страницы, уровень заголовка, границы таблиц)
хранятся отдельно от пользовательского текста.  Для plain-text сериализации
используются private-use маркеры с однозначным экранированием, поэтому
пользовательский текст, похожий на служебный маркер, никогда не превращается
в метаданные и не теряется.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

# Имя формата JSON-артефакта parsed-документа.
ARTIFACT_FORMAT = "knowledge-extraction-v1"

# Private-use символы не встречаются в обычных текстах и позволяют однозначно
# отделить служебные маркеры от пользовательского содержимого.
_RESERVED_CHAR = "\ue000"
_PAGE_MARKER_PREFIX = "\ue000PAGE:"
_PAGE_MARKER_SUFFIX = "\ue001"
_PAGE_MARKER_RE = re.compile(r"^\ue000PAGE:(\d+)\ue001$")
_TABLE_HEADER_MARKER_PREFIX = "\ue000TABLE_HEADER:"
_TABLE_HEADER_MARKER_RE = re.compile(r"^\ue000TABLE_HEADER:(\d+)\ue001$")
_LITERAL_LINE_PREFIX = "\ue000LIT:"

_HEADING_LINE_RE = re.compile(r"^(#{1,9})[ \t]+(.+)$")
_LIST_LINE_RE = re.compile(r"^([ \t]*)(?:[-*+•]|\d+[.)])(?:[ \t]+)\S")
_TABLE_ROW_RE = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_TABLE_SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")

VALID_BLOCK_KINDS = frozenset({"heading", "paragraph", "list", "table"})


@dataclass(frozen=True, slots=True)
class ExtractedBlock:
    """Один семантический блок документа."""

    kind: str
    text: str = ""
    level: int | None = None
    page: int | None = None
    rows: tuple[tuple[str, ...], ...] = ()
    header_rows: int = 0

    def has_content(self) -> bool:
        if self.kind == "table":
            return any(cell.strip() for row in self.rows for cell in row)
        return bool(self.text.strip())


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    """Результат извлечения файла: последовательность семантических блоков."""

    blocks: tuple[ExtractedBlock, ...] = ()

    def has_indexable_content(self) -> bool:
        """Есть ли в документе реальный пользовательский текст.

        Служебные маркеры страниц не являются блоками и не считаются
        содержимым, поэтому PDF без текста (даже с закладками) не индексируется.
        """
        return any(block.has_content() for block in self.blocks)

    def to_text(
        self,
        *,
        include_page_markers: bool = False,
        escape_for_reparse: bool = False,
    ) -> str:
        """Отрисовать документ в plain-text.

        ``include_page_markers`` используется для обратной совместимости
        ``TextExtractor.extract()``: chunker сможет распознать страницы.
        ``escape_for_reparse`` экранирует пользовательские строки, которые
        иначе были бы приняты за структурные markdown-подобные элементы.
        Для предпросмотра пользователю оба флага выключены.
        """
        parts: list[str] = []
        last_page: int | None = None
        for block in self.blocks:
            if not block.has_content():
                continue
            if (
                include_page_markers
                and block.page is not None
                and block.page != last_page
            ):
                parts.append(f"{_PAGE_MARKER_PREFIX}{block.page}{_PAGE_MARKER_SUFFIX}")
                last_page = block.page
            rendered = _render_block(block, escape_for_reparse=escape_for_reparse)
            if rendered:
                parts.append(rendered)
        return "\n\n".join(parts)


def escape_reserved(text: str) -> str:
    """Экранировать private-use символ в пользовательском тексте."""
    return text.replace(_RESERVED_CHAR, _RESERVED_CHAR * 2)


def unescape_reserved(text: str) -> str:
    """Снять экранирование private-use символа (обратно ``escape_reserved``)."""
    return text.replace(_RESERVED_CHAR * 2, _RESERVED_CHAR)


def _render_block(block: ExtractedBlock, *, escape_for_reparse: bool) -> str:
    if block.kind == "heading":
        level = min(9, max(1, block.level or 1))
        title = " ".join(block.text.splitlines()).strip()
        if escape_for_reparse:
            title = escape_reserved(title)
        return f"{'#' * level} {title}" if title else ""

    if block.kind == "list":
        lines = block.text.splitlines()
        rendered_lines: list[str] = []
        for line in lines:
            if not line.strip():
                continue
            escaped = escape_reserved(line) if escape_for_reparse else line
            if (
                escape_for_reparse
                and not _LIST_LINE_RE.match(line)
                and _looks_like_structural_line(line)
            ):
                # Продолжение элемента списка не должно выглядеть как
                # заголовок/таблица/новый маркер при обратном разборе.
                escaped = f"{_LITERAL_LINE_PREFIX}{escaped}"
            rendered_lines.append(escaped)
        return "\n".join(rendered_lines)

    if block.kind == "table":
        rendered_rows: list[str] = []
        for row in block.rows:
            cells = [escape_table_cell(cell) for cell in row]
            if escape_for_reparse:
                cells = [escape_reserved(cell) for cell in cells]
            rendered_rows.append("| " + " | ".join(cells) + " |")
        header_count = min(max(block.header_rows, 0), len(block.rows))
        if escape_for_reparse and header_count > 0:
            rendered_rows.insert(
                0, f"{_TABLE_HEADER_MARKER_PREFIX}{header_count}\ue001"
            )
        return "\n".join(rendered_rows)

    lines = block.text.splitlines()
    rendered_para: list[str] = []
    for line in lines:
        escaped = escape_reserved(line) if escape_for_reparse else line
        if escape_for_reparse and _looks_like_structural_line(line):
            escaped = f"{_LITERAL_LINE_PREFIX}{escaped}"
        rendered_para.append(escaped)
    return "\n".join(rendered_para)


def _looks_like_structural_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    # PUA-маркеры всегда экранируются отдельно (escape_reserved), поэтому
    # дополнительный LIT-префикс им не нужен.
    if _HEADING_LINE_RE.match(line):
        return True
    if _LIST_LINE_RE.match(line):
        return True
    return bool(_TABLE_ROW_RE.match(line))


def escape_table_cell(cell: str) -> str:
    """Однозначно закодировать содержимое ячейки таблицы в одной строке.

    Простые ячейки остаются как есть (``A``), а ячейки с ``|``, кавычками,
    обратными слэшами, переносами строк или краевыми пробелами кодируются как
    JSON-строка.  Внутри кавычек ``|`` и слова многострочного текста остаются
    читаемыми, при этом границы ячейки не ломаются.
    """
    normalized = cell.replace("\r\n", "\n").replace("\r", "\n")
    if normalized and (
        any(ch in normalized for ch in ("|", "\\", '"', "\n"))
        or normalized != normalized.strip()
    ):
        return json.dumps(normalized, ensure_ascii=False)
    return normalized


def unescape_table_cell(cell: str) -> str:
    """Декодировать legacy-ячейку с ``\\|``/``\\n`` экранированием."""
    out: list[str] = []
    i = 0
    while i < len(cell):
        ch = cell[i]
        if ch == "\\" and i + 1 < len(cell):
            nxt = cell[i + 1]
            if nxt == "\\":
                out.append("\\")
            elif nxt == "|":
                out.append("|")
            elif nxt == "n":
                out.append("\n")
            else:
                out.append("\\")
                out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _decode_table_cell(cell: str) -> str:
    if len(cell) >= 2 and cell.startswith('"') and cell.endswith('"'):
        try:
            decoded = json.loads(cell)
        except json.JSONDecodeError:
            decoded = None
        if isinstance(decoded, str):
            return decoded
    return unescape_table_cell(cell)


def parse_table_row(
    line: str, *, decode_service_markers: bool = True
) -> tuple[str, ...]:
    """Разобрать строку markdown-подобной таблицы.

    Поддерживаются JSON-кодированные ячейки (``"a | b"``) и legacy
    экранирование ``\\|``; пустые ячейки сохраняются. При
    ``decode_service_markers=False`` пользовательские PUA-последовательности
    не декодируются.
    """
    stripped = line.strip()

    def decode_cell(value: str) -> str:
        decoded = _decode_table_cell(value)
        return unescape_reserved(decoded) if decode_service_markers else decoded

    if not stripped.startswith("|") or not stripped.endswith("|"):
        # На всякий случай не теряем содержимое.
        return tuple(decode_cell(part.strip()) for part in stripped.split("|"))
    inner = stripped[1:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    in_quotes = False
    for ch in inner:
        if escaped:
            current.append("\\")
            current.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
            current.append(ch)
            continue
        if ch == "|" and not in_quotes:
            cells.append("".join(current))
            current = []
            continue
        current.append(ch)
    if escaped:
        current.append("\\")
    cells.append("".join(current))
    # Рендер добавляет по одному пробелу вокруг разделителя.
    cleaned: list[str] = []
    for cell in cells:
        cell = cell.removeprefix(" ")
        cell = cell.removesuffix(" ")
        cleaned.append(decode_cell(cell))
    return tuple(cleaned)


def is_separator_row(row: tuple[str, ...]) -> bool:
    if not row:
        return False
    return all(_TABLE_SEPARATOR_CELL_RE.match(cell.strip()) for cell in row)


def parse_plain_text_blocks(
    text: str,
    *,
    allow_page_markers: bool = True,
    interpret_service_markers: bool = True,
) -> list[ExtractedBlock]:
    """Разобрать plain-text в семантические блоки.

    Поддерживаются markdown-подобные заголовки ``#`` (уровни 1–9), списки,
    pipe-таблицы с экранированием и абзацы.

    ``interpret_service_markers=True`` включает внутренний экранированный
    формат (LIT-префиксы, удвоенные PUA-маркеры). Пользовательский TXT-текст
    разбирается с ``False``, чтобы последовательности вида ``\\ue000LIT:``
    или ``\\ue000\\ue000`` оставались его содержимым без изменений.
    """
    blocks: list[ExtractedBlock] = []
    paragraph_lines: list[str] = []
    list_lines: list[str] = []
    table_rows: list[tuple[str, ...]] = []
    current_page: int | None = None
    pending_table_header_rows = 0

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        if not paragraph_lines:
            return
        content = "\n".join(paragraph_lines)
        paragraph_lines = []
        if content.strip():
            blocks.append(
                ExtractedBlock(kind="paragraph", text=content, page=current_page)
            )

    def flush_list() -> None:
        nonlocal list_lines
        if not list_lines:
            return
        content = "\n".join(list_lines)
        list_lines = []
        if content.strip():
            blocks.append(ExtractedBlock(kind="list", text=content, page=current_page))

    def flush_table() -> None:
        nonlocal table_rows, pending_table_header_rows
        if not table_rows:
            pending_table_header_rows = 0
            return
        rows = tuple(table_rows)
        table_rows = []
        pending_header = pending_table_header_rows
        pending_table_header_rows = 0
        if not any(cell.strip() for row in rows for cell in row):
            return
        # Явный служебный маркер (из внутренней сериализации) имеет приоритет.
        # Иначе заголовок plain-text таблицы определяется только строкой-
        # разделителем markdown (|---|---|). Без них первая строка — данные.
        header_rows = 0
        if pending_header > 0:
            header_rows = min(pending_header, len(rows))
        else:
            for index, row in enumerate(rows):
                if index >= 1 and is_separator_row(row):
                    header_rows = index + 1
                    break
        blocks.append(
            ExtractedBlock(
                kind="table",
                page=current_page,
                rows=rows,
                header_rows=min(header_rows, len(rows)),
            )
        )

    def flush_all() -> None:
        flush_paragraph()
        flush_list()
        flush_table()

    def decode_content(value: str) -> str:
        return unescape_reserved(value) if interpret_service_markers else value

    for raw_line in text.split("\n"):
        line = raw_line.rstrip("\r")
        stripped = line.strip()

        if not stripped:
            flush_all()
            continue

        if allow_page_markers:
            page_match = _PAGE_MARKER_RE.match(stripped)
            if page_match:
                flush_all()
                current_page = int(page_match.group(1))
                continue

        if interpret_service_markers:
            header_match = _TABLE_HEADER_MARKER_RE.match(stripped)
            if header_match:
                flush_all()
                pending_table_header_rows = int(header_match.group(1))
                continue

        if interpret_service_markers and line.startswith(_LITERAL_LINE_PREFIX):
            literal = unescape_reserved(line[len(_LITERAL_LINE_PREFIX) :])
            if list_lines and literal[:1] in {" ", "\t"}:
                list_lines.append(literal)
                continue
            flush_list()
            flush_table()
            paragraph_lines.append(literal)
            continue

        if (
            list_lines
            and (line[:1] in {" ", "\t"} or _LIST_LINE_RE.match(line))
            and (_LIST_LINE_RE.match(line) or not _looks_like_structural_line(line))
        ):
            # Продолжение или вложенный элемент текущего списка.
            list_lines.append(decode_content(line))
            continue

        heading_match = _HEADING_LINE_RE.match(line)
        if heading_match:
            flush_all()
            blocks.append(
                ExtractedBlock(
                    kind="heading",
                    text=decode_content(heading_match.group(2).strip()),
                    level=len(heading_match.group(1)),
                    page=current_page,
                )
            )
            continue

        if _TABLE_ROW_RE.match(line):
            flush_paragraph()
            flush_list()
            table_rows.append(
                parse_table_row(
                    line,
                    decode_service_markers=interpret_service_markers,
                )
            )
            continue

        list_match = _LIST_LINE_RE.match(line)
        if list_match:
            flush_paragraph()
            flush_table()
            list_lines.append(decode_content(line))
            continue

        flush_table()
        flush_list()
        paragraph_lines.append(decode_content(line))

    flush_all()
    return blocks


def serialize_extracted_document(document: ExtractedDocument) -> str:
    """Сериализовать документ в JSON-артефакт (детерминированно)."""
    payload = {
        "format": ARTIFACT_FORMAT,
        "blocks": [
            {
                "kind": block.kind,
                "text": block.text,
                "level": block.level,
                "page": block.page,
                "rows": [list(row) for row in block.rows],
                "header_rows": block.header_rows,
            }
            for block in document.blocks
            if block.has_content()
        ],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def deserialize_extracted_document(raw: str) -> ExtractedDocument | None:
    """Прочитать JSON-артефакт; для legacy plain-text вернуть ``None``."""
    if not raw.lstrip().startswith("{"):
        return None
    try:
        payload: Any = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("format") != ARTIFACT_FORMAT:
        return None
    raw_blocks = payload.get("blocks")
    if not isinstance(raw_blocks, list):
        raise ValueError(  # noqa: TRY004
            "Повреждённый parsed-артефакт: blocks должен быть списком"
        )

    blocks: list[ExtractedBlock] = []
    for raw_block in raw_blocks:
        if not isinstance(raw_block, dict):
            raise ValueError(  # noqa: TRY004
                "Повреждённый parsed-артефакт: блок должен быть объектом"
            )
        kind = raw_block.get("kind")
        if kind not in VALID_BLOCK_KINDS:
            raise ValueError(
                f"Повреждённый parsed-артефакт: неизвестный вид блока {kind!r}"
            )
        text = raw_block.get("text", "")
        if not isinstance(text, str):
            raise ValueError(  # noqa: TRY004
                "Повреждённый parsed-артефакт: text должен быть строкой"
            )
        level = raw_block.get("level")
        page = raw_block.get("page")
        if level is not None and not isinstance(level, int):
            raise ValueError("Повреждённый parsed-артефакт: level должен быть числом")
        if page is not None and not isinstance(page, int):
            raise ValueError("Повреждённый parsed-артефакт: page должен быть числом")
        raw_rows = raw_block.get("rows", [])
        if not isinstance(raw_rows, list):
            raise ValueError(  # noqa: TRY004
                "Повреждённый parsed-артефакт: rows должен быть списком"
            )
        rows: list[tuple[str, ...]] = []
        for raw_row in raw_rows:
            if not isinstance(raw_row, list) or not all(
                isinstance(cell, str) for cell in raw_row
            ):
                raise ValueError("Повреждённый parsed-артефакт: строка таблицы")
            rows.append(tuple(raw_row))
        header_rows = raw_block.get("header_rows", 0)
        if not isinstance(header_rows, int) or header_rows < 0:
            raise ValueError(
                "Повреждённый parsed-артефакт: header_rows должен быть >= 0"
            )
        blocks.append(
            ExtractedBlock(
                kind=kind,
                text=text,
                level=level,
                page=page,
                rows=tuple(rows),
                header_rows=min(header_rows, len(rows)),
            )
        )
    return ExtractedDocument(blocks=tuple(blocks))
