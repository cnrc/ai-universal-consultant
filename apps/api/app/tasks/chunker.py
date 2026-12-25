from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.core.config import settings
from app.tasks.document_blocks import (
    ExtractedBlock,
    ExtractedDocument,
    escape_table_cell,
    parse_plain_text_blocks,
)
from app.tasks.tokenizer import count_tokens as _count_tokens
from app.tasks.tokenizer import get_tokenizer_info, split_text_by_tokens

logger = logging.getLogger(__name__)

# Регулярные выражения для plain-text fallback (ExtractedDocument приходит
# уже структурированным, поэтому пользовательский текст с '#'/'|' не
# переинтерпретируется).
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])[ \t]+")
_LIST_MARKER_RE = re.compile(r"^([ \t]*)(?:[-*+•]|\d+[.)])[ \t]+\S")
_LEADING_WS_RE = re.compile(r"^[ \t]*")
# Разбиваем слова/строки только по ASCII whitespace: NBSP (U+00A0),
# narrow NBSP (U+202F) и другие значимые Unicode-пробелы остаются в тексте.
_WORD_SPLIT_RE = re.compile(r"[ \t\n\r\f\v]+")
_ASCII_WS_CHARS = " \t\n\r\f\v"


@dataclass(frozen=True, slots=True)
class TextChunk:
    content: str
    chunk_index: int
    page: int | None
    section: str | None
    heading: str | None
    token_count: int


@dataclass(slots=True)
class _Unit:
    text: str
    separator: str
    page: int | None
    section: str | None
    heading: str | None
    context_id: tuple[int, ...]
    kind: str  # heading | paragraph | list | table | token
    overlap_allowed: bool = True
    standalone: bool = False


@dataclass(slots=True)
class _Piece:
    text: str
    separator: str
    kind: str


@dataclass(frozen=True, slots=True)
class _BlockContext:
    page: int | None
    section: str | None
    heading: str | None
    context_id: tuple[int, ...]


def count_tokens(text: str, model: str | None = None) -> int:
    return _count_tokens(text, model)


def _resolve_chunk_params(
    chunk_size: int | None, overlap: int | None
) -> tuple[int, int]:
    cs = settings.KNOWLEDGE_CHUNK_SIZE if chunk_size is None else chunk_size
    ov = settings.KNOWLEDGE_CHUNK_OVERLAP if overlap is None else overlap
    return cs, ov


def get_chunking_version(
    chunk_size: int | None = None, overlap: int | None = None
) -> str:
    cs, ov = _resolve_chunk_params(chunk_size, overlap)
    tokenizer = get_tokenizer_info(settings.EMBEDDING_MODEL)
    return f"{settings.CHUNKING_VERSION}-cs{cs}-ov{ov}-tok-{tokenizer.version}"


def chunk_text(
    text: str | ExtractedDocument,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[TextChunk]:
    """Разбить документ на чанки по структуре и реальному лимиту токенов.

    ``chunk_size`` и ``overlap`` задаются в токенах embedding-модели.
    Для ``str`` поддерживается markdown-подобная разметка (заголовки 1–9,
    списки, pipe-таблицы, однозначно экранированные маркеры страниц).
    """
    cs, ov = _resolve_chunk_params(chunk_size, overlap)
    _validate_chunk_params(cs, ov)

    if isinstance(text, ExtractedDocument):
        blocks = list(text.blocks)
    else:
        if not text or not text.strip():
            return []
        blocks = parse_plain_text_blocks(text, allow_page_markers=True)
    if not blocks:
        return []

    units = _blocks_to_units(blocks, cs)
    if not units:
        return []
    return _pack_units(units, cs, ov)


def _validate_chunk_params(chunk_size: int, overlap: int) -> None:
    if chunk_size <= 0:
        raise ValueError("chunk_size должен быть положительным")
    if overlap < 0:
        raise ValueError("overlap не может быть отрицательным")
    if overlap >= chunk_size:
        raise ValueError("overlap должен быть меньше chunk_size")
    limit_getter = getattr(settings, "embedding_input_token_limit", None)
    limit = (
        limit_getter()
        if callable(limit_getter)
        else settings.EMBEDDING_MAX_INPUT_TOKENS
    )
    if chunk_size > limit:
        raise ValueError("chunk_size не должен превышать лимит входа embedding-модели")


def _assign_contexts(
    blocks: list[ExtractedBlock],
) -> list[tuple[ExtractedBlock, _BlockContext]]:
    active: dict[int, tuple[int, str]] = {}
    next_node_id = 0
    assigned: list[tuple[ExtractedBlock, _BlockContext]] = []
    for block in blocks:
        page = block.page
        if block.kind == "heading":
            next_node_id += 1
            level = min(9, max(1, block.level or 1))
            title = block.text.strip(" \t\n\r")
            active[level] = (next_node_id, title)
            for deeper in [key for key in active if key > level]:
                del active[deeper]
            ordered_levels = sorted(active)
            heading_section = " > ".join(active[key][1] for key in ordered_levels)
            context_id = tuple(active[key][0] for key in ordered_levels)
            ctx = _BlockContext(
                page=page,
                section=heading_section or None,
                heading=title or None,
                context_id=context_id,
            )
            assigned.append((block, ctx))
            continue
        ordered_levels = sorted(active)
        body_section: str | None = (
            " > ".join(active[key][1] for key in ordered_levels) if active else None
        )
        heading = active[ordered_levels[-1]][1] if ordered_levels else None
        context_id = tuple(active[key][0] for key in ordered_levels)
        ctx = _BlockContext(
            page=page,
            section=body_section,
            heading=heading,
            context_id=context_id,
        )
        assigned.append((block, ctx))
    return assigned


def _blocks_to_units(blocks: list[ExtractedBlock], chunk_size: int) -> list[_Unit]:
    units: list[_Unit] = []
    for block, ctx in _assign_contexts(blocks):
        units.extend(_block_to_units(block, ctx, chunk_size))
    return [unit for unit in units if unit.text.strip()]


def _make_unit(
    piece: _Piece,
    ctx: _BlockContext,
    *,
    kind: str | None = None,
    overlap_allowed: bool | None = None,
    standalone: bool = False,
) -> _Unit:
    unit_kind = kind or (piece.kind if piece.kind != "token" else "token")
    if overlap_allowed is None:
        overlap_allowed = unit_kind != "token"
    return _Unit(
        text=piece.text,
        separator=piece.separator,
        page=ctx.page,
        section=ctx.section,
        heading=ctx.heading,
        context_id=ctx.context_id,
        kind=unit_kind,
        overlap_allowed=overlap_allowed,
        standalone=standalone,
    )


def _block_to_units(
    block: ExtractedBlock, ctx: _BlockContext, chunk_size: int
) -> list[_Unit]:
    if not block.has_content():
        return []

    if block.kind == "heading":
        display = (
            f"{'#' * min(9, max(1, block.level or 1))} "
            f"{block.text.strip(' \t\n\r')}"
        )
        if count_tokens(display) <= chunk_size:
            return [
                _make_unit(
                    _Piece(display, "\n\n", "heading"),
                    ctx,
                    kind="heading",
                    overlap_allowed=False,
                )
            ]
        pieces = _split_large_block(display, chunk_size, kind="heading")
        units: list[_Unit] = []
        for index, piece in enumerate(pieces):
            piece.separator = "\n\n" if index == 0 else piece.separator
            piece.kind = "heading"
            units.append(
                _make_unit(
                    piece,
                    ctx,
                    kind="heading",
                    overlap_allowed=False,
                )
            )
        return units

    if block.kind == "table":
        rendered_chunks = _split_table_to_chunks(block, chunk_size)
        units = []
        for rendered in rendered_chunks:
            if not rendered.strip():
                continue
            units.append(
                _make_unit(
                    _Piece(rendered, "\n\n", "table"),
                    ctx,
                    kind="table",
                    overlap_allowed=False,
                    standalone=True,
                )
            )
        return units

    if block.kind == "list":
        if count_tokens(block.text) <= chunk_size:
            return [_make_unit(_Piece(block.text, "\n\n", "list"), ctx, kind="list")]
        return _split_list_block(block.text, ctx, chunk_size)

    # paragraph
    if count_tokens(block.text) <= chunk_size:
        return [
            _make_unit(_Piece(block.text, "\n\n", "paragraph"), ctx, kind="paragraph")
        ]
    return _split_paragraph_block(block.text, ctx, chunk_size)


def _split_large_block(
    text: str, chunk_size: int, *, kind: str = "paragraph"
) -> list[_Piece]:
    return _split_text_pieces(
        text,
        chunk_size,
        kind=kind,
        first_separator="\n\n",
    )


def _split_paragraph_block(
    text: str, ctx: _BlockContext, chunk_size: int
) -> list[_Unit]:
    pieces = _split_text_pieces(
        text, chunk_size, kind="paragraph", first_separator="\n\n"
    )
    return [_make_unit(piece, ctx) for piece in pieces if piece.text.strip()]


def _split_list_block(text: str, ctx: _BlockContext, chunk_size: int) -> list[_Unit]:
    groups: list[str] = []
    current: list[str] = []
    base_indent: int | None = None
    for line in text.split("\n"):
        if not line.strip(" \t"):
            continue
        match = _LIST_MARKER_RE.match(line)
        if match is not None:
            indent = len(match.group(1).replace("\t", "  "))
            if base_indent is None:
                base_indent = indent
            if indent <= base_indent and current:
                groups.append("\n".join(current))
                current = [line.rstrip(" \t")]
            else:
                current.append(line.rstrip(" \t"))
        elif current:
            current.append(line.rstrip(" \t"))
        else:
            current = [line.rstrip(" \t")]
    if current:
        groups.append("\n".join(current))
    if len(groups) <= 1:
        pieces = _split_text_pieces(
            text, chunk_size, kind="list", first_separator="\n\n"
        )
        return [_make_unit(piece, ctx) for piece in pieces if piece.text.strip()]

    units: list[_Unit] = []
    for index, group in enumerate(groups):
        separator = "\n\n" if index == 0 else "\n"
        if count_tokens(group) <= chunk_size:
            units.append(_make_unit(_Piece(group, separator, "list"), ctx, kind="list"))
            continue
        pieces = _split_text_pieces(
            group, chunk_size, kind="list", first_separator=separator
        )
        for piece in pieces:
            if piece.text.strip():
                units.append(_make_unit(piece, ctx))
    return units


def _split_sentences(text: str) -> list[str]:
    leading_match = _LEADING_WS_RE.match(text)
    leading = leading_match.group(0) if leading_match else ""
    body = text[len(leading) :]
    parts = [
        part.strip(" \t") for part in _SENTENCE_END_RE.split(body) if part.strip(" \t")
    ]
    if len(parts) <= 1:
        return [text]
    parts[0] = leading + parts[0]
    return parts


def _split_long_token(token: str, chunk_size: int) -> list[str]:
    return split_text_by_tokens(token, chunk_size)


def _split_text_pieces(
    text: str,
    chunk_size: int,
    *,
    kind: str,
    first_separator: str,
) -> list[_Piece]:
    if not text or not text.strip():
        return []
    if count_tokens(text) <= chunk_size:
        return [_Piece(text, first_separator, kind)]

    if "\n\n" in text:
        segments = [
            segment for segment in re.split(r"\n\n+", text) if segment.strip(" \t\n")
        ]
        if len(segments) > 1:
            out: list[_Piece] = []
            for index, segment in enumerate(segments):
                sep = first_separator if index == 0 else "\n\n"
                out.extend(
                    _split_text_pieces(
                        segment, chunk_size, kind=kind, first_separator=sep
                    )
                )
            if out:
                return out

    if "\n" in text:
        lines = [line for line in text.split("\n") if line.strip(" \t")]
        if len(lines) > 1:
            out = []
            for index, line in enumerate(lines):
                sep = first_separator if index == 0 else "\n"
                out.extend(
                    _split_text_pieces(line, chunk_size, kind=kind, first_separator=sep)
                )
            if out:
                return out

    sentences = _split_sentences(text)
    if len(sentences) > 1:
        out = []
        for index, sentence in enumerate(sentences):
            sep = first_separator if index == 0 else " "
            out.extend(
                _split_text_pieces(sentence, chunk_size, kind=kind, first_separator=sep)
            )
        if out:
            return out

    words_text = text.strip(_ASCII_WS_CHARS)
    words = [word for word in _WORD_SPLIT_RE.split(words_text) if word]
    if len(words) > 1:
        leading_match = _LEADING_WS_RE.match(text)
        leading = leading_match.group(0) if leading_match else ""
        if leading:
            words[0] = leading + words[0]
        if kind == "heading" and not words[0].strip("#") and len(words) >= 2:
            # Не отрываем markdown-префикс заголовка от первого слова/токена.
            words = [f"{words[0]} {words[1]}", *words[2:]]
        out = []
        first = True
        for word in words:
            word_sep = first_separator if first else " "
            if count_tokens(word) > chunk_size:
                long_parts = _split_long_token(word, chunk_size)
                for part_index, part in enumerate(long_parts):
                    part_sep = word_sep if part_index == 0 else ""
                    part_kind = "token" if len(long_parts) > 1 else kind
                    out.append(_Piece(part, part_sep, part_kind))
            else:
                out.append(_Piece(word, word_sep, kind))
            first = False
        if out:
            return out

    stripped = text.strip(_ASCII_WS_CHARS)
    parts = _split_long_token(stripped, chunk_size)
    if len(parts) == 1 and count_tokens(parts[0]) > chunk_size:
        # Контракт split_text_by_tokens нарушен быть не должен; страхуемся
        # принудительным разбиением по символам с проверкой токенов.
        parts = _fallback_char_split(stripped, chunk_size)
    return [
        _Piece(
            part,
            first_separator if index == 0 else "",
            "token" if len(parts) > 1 else kind,
        )
        for index, part in enumerate(parts)
        if part
    ]


def _fallback_char_split(text: str, chunk_size: int) -> list[str]:
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = start + 1
        last_good = start + 1
        while end <= len(text):
            if count_tokens(text[start:end]) <= chunk_size:
                last_good = end
                end += 1
            else:
                break
        parts.append(text[start:last_good])
        start = last_good
    return parts


def _split_by_words(text: str, chunk_size: int) -> list[str]:
    """Разбить текст по словам, корректно обрабатывая длинные токены.

    Контракт: каждая возвращаемая часть <= chunk_size токенов независимо от
    того, находится ли длинное слово в начале, середине или конце текста.
    """
    result: list[str] = []
    current: list[str] = []
    stripped_text = text.strip(_ASCII_WS_CHARS)
    words = [word for word in _WORD_SPLIT_RE.split(stripped_text) if word]
    for word in words:
        word_tokens = count_tokens(word)
        if word_tokens > chunk_size:
            if current:
                result.append(" ".join(current))
                current = []
            result.extend(_split_long_token(word, chunk_size))
            continue
        candidate = " ".join([*current, word])
        if current and count_tokens(candidate) > chunk_size:
            result.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        result.append(" ".join(current))
    if not result:
        return _split_long_token(stripped_text, chunk_size) if stripped_text else []
    return result


def _render_table_rows(
    rows: list[tuple[str, ...]] | tuple[tuple[str, ...], ...],
) -> str:
    rendered: list[str] = []
    for row in rows:
        cells = [escape_table_cell(cell) for cell in row]
        rendered.append("| " + " | ".join(cells) + " |")
    return "\n".join(rendered)


def _split_table_to_chunks(block: ExtractedBlock, chunk_size: int) -> list[str]:
    rows = [tuple(row) for row in block.rows]
    if not rows or not any(cell.strip() for row in rows for cell in row):
        return []
    whole = _render_table_rows(rows)
    if count_tokens(whole) <= chunk_size:
        return [whole]

    header_count = min(max(0, block.header_rows), len(rows))
    header_rows = rows[:header_count]
    header_text = _render_table_rows(header_rows) if header_rows else ""
    if header_text and count_tokens(header_text) > chunk_size:
        header_rows = []
        header_text = ""
    body = rows[header_count:] if header_rows else rows
    if not body:
        # Таблица состоит только из слишком большой шапки — режем как текст.
        return [
            piece.text
            for piece in _split_text_pieces(
                whole, chunk_size, kind="table", first_separator="\n\n"
            )
            if piece.text.strip()
        ]

    chunks: list[str] = []
    current_rows: list[tuple[str, ...]] = []
    header_emitted = False

    def render_current(extra: list[tuple[str, ...]] | None = None) -> str:
        current_render = _render_table_rows(current_rows + (extra or []))
        if header_rows:
            return f"{header_text}\n{current_render}"
        return current_render

    def flush_current() -> None:
        nonlocal current_rows, header_emitted
        if not current_rows:
            return
        chunks.append(render_current())
        if header_rows:
            header_emitted = True
        current_rows = []

    for row in body:
        row_text = _render_table_rows([row])
        if count_tokens(row_text) > chunk_size:
            flush_current()
            pieces = _split_text_pieces(
                row_text, chunk_size, kind="table", first_separator="\n"
            )
            for piece in pieces:
                if not piece.text.strip():
                    continue
                if header_rows:
                    candidate = f"{header_text}\n{piece.text}"
                    if count_tokens(candidate) <= chunk_size:
                        chunks.append(candidate)
                        header_emitted = True
                        continue
                    if not header_emitted:
                        chunks.append(header_text)
                        header_emitted = True
                chunks.append(piece.text)
            continue

        if current_rows:
            if count_tokens(render_current([row])) <= chunk_size:
                current_rows.append(row)
                continue
            flush_current()

        # current_rows пуст
        if header_rows:
            if count_tokens(f"{header_text}\n{row_text}") <= chunk_size:
                current_rows = [row]
                continue
            if not header_emitted:
                chunks.append(header_text)
                header_emitted = True
            chunks.append(row_text)
            continue
        current_rows = [row]

    flush_current()
    if header_rows and not header_emitted and header_text:
        # Шапка не попала ни в один чанк (например, пустое тело).
        chunks.insert(0, header_text)
    return [chunk for chunk in chunks if chunk.strip()]


def _render_units(units: list[_Unit]) -> str:
    if not units:
        return ""
    parts = [units[0].text]
    for unit in units[1:]:
        parts.append(unit.separator)
        parts.append(unit.text)
    return "".join(parts)


def _same_context(a: _Unit, b: _Unit) -> bool:
    return (
        a.page == b.page
        and a.context_id == b.context_id
        and a.section == b.section
        and a.heading == b.heading
    )


def _take_overlap_units(
    previous_units: list[_Unit],
    next_unit: _Unit,
    chunk_size: int,
    overlap: int,
) -> list[_Unit]:
    """Подобрать непрерывный хвост предыдущего чанка из целых блоков.

    Overlap никогда не разрывает семантический блок и не пересекает границы
    разделов/страниц; при нехватке бюджета перекрытие уменьшается вплоть до
    нуля.
    """
    if (
        overlap <= 0
        or not previous_units
        or next_unit.kind in {"heading", "table"}
        or next_unit.standalone
        or not next_unit.overlap_allowed
    ):
        return []
    if not _same_context(previous_units[-1], next_unit):
        return []
    selected: list[_Unit] = []
    for unit in reversed(previous_units):
        if (
            unit.kind in {"heading", "table"}
            or unit.standalone
            or not unit.overlap_allowed
            or not _same_context(unit, next_unit)
        ):
            break
        trial = [unit, *selected]
        overlap_text = _render_units(trial)
        if count_tokens(overlap_text) > overlap:
            # Целый блок не помещается в бюджет перекрытия — не режем его.
            break
        if count_tokens(_render_units([*trial, next_unit])) > chunk_size:
            break
        selected = trial
    return selected


def _split_oversized_chunk(
    content: str, chunk_size: int, meta: _Unit
) -> list[TextChunk]:
    parts = split_text_by_tokens(content, chunk_size)
    chunks: list[TextChunk] = []
    for part in parts:
        if not part.strip():
            continue
        chunks.append(
            TextChunk(
                content=part,
                chunk_index=0,
                page=meta.page,
                section=meta.section,
                heading=meta.heading,
                token_count=count_tokens(part),
            )
        )
    return chunks


def _pack_units(units: list[_Unit], chunk_size: int, overlap: int) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    current: list[_Unit] = []
    last_units: list[_Unit] = []

    def emit(units_to_emit: list[_Unit]) -> None:
        nonlocal last_units
        if not units_to_emit:
            return
        meta = units_to_emit[0]
        content = _render_units(units_to_emit)
        if not content.strip():
            return
        token_count = count_tokens(content)
        if token_count > chunk_size:
            # Страховка: контракт размера уже проверялся при нарезке, но
            # финальный размер обязан соответствовать реальному токенизатору.
            chunks.extend(_split_oversized_chunk(content, chunk_size, meta))
            last_units = []
            return
        chunks.append(
            TextChunk(
                content=content,
                chunk_index=0,
                page=meta.page,
                section=meta.section,
                heading=meta.heading,
                token_count=token_count,
            )
        )
        last_units = list(units_to_emit)

    def flush() -> None:
        nonlocal current
        if not current:
            return
        emit(current)
        current = []

    index = 0
    iterations = 0
    max_iterations = len(units) * 4 + 10
    while index < len(units):
        iterations += 1
        if iterations > max_iterations:
            raise RuntimeError(
                "Упаковка чанков не завершилась за ожидаемое число шагов"
            )
        unit = units[index]

        if current and not _same_context(current[-1], unit):
            flush()
            continue

        if current and (unit.standalone or current[0].standalone):
            flush()
            continue

        if not current:
            if unit.standalone:
                emit([unit])
                index += 1
                continue
            overlap_units = _take_overlap_units(last_units, unit, chunk_size, overlap)
            candidate = [*overlap_units, unit]
            if count_tokens(_render_units(candidate)) > chunk_size:
                # Уменьшаем перекрытие по целым блокам, не трогая новый блок.
                while overlap_units:
                    overlap_units = overlap_units[1:]
                    candidate = [*overlap_units, unit]
                    if count_tokens(_render_units(candidate)) <= chunk_size:
                        break
                else:
                    candidate = [unit]
            if count_tokens(unit.text) > chunk_size:
                # Не должно случаться после _blocks_to_units; страхуемся.
                pieces = _split_long_token(unit.text, chunk_size)
                for piece in pieces:
                    if piece.strip():
                        chunks.append(
                            TextChunk(
                                content=piece,
                                chunk_index=0,
                                page=unit.page,
                                section=unit.section,
                                heading=unit.heading,
                                token_count=count_tokens(piece),
                            )
                        )
                last_units = []
                index += 1
                continue
            current = candidate
            index += 1
            continue

        candidate = [*current, unit]
        if count_tokens(_render_units(candidate)) <= chunk_size:
            current = candidate
            index += 1
            continue
        flush()
        # Повторная попытка для того же unit (с overlap) на следующей итерации.

    flush()

    # Финальная проверка контракта: каждый чанк не пуст, token_count точен
    # и не превышает chunk_size; нумерация последовательная.
    final: list[TextChunk] = []
    for chunk in chunks:
        if not chunk.content.strip():
            continue
        if chunk.token_count > chunk_size:
            meta = _Unit(
                text="",
                separator="",
                page=chunk.page,
                section=chunk.section,
                heading=chunk.heading,
                context_id=(),
                kind="paragraph",
            )
            split_chunks = _split_oversized_chunk(chunk.content, chunk_size, meta)
        else:
            split_chunks = [chunk]
        for split_chunk in split_chunks:
            actual_tokens = count_tokens(split_chunk.content)
            if actual_tokens <= 0:
                continue
            final.append(
                TextChunk(
                    content=split_chunk.content,
                    chunk_index=len(final),
                    page=chunk.page,
                    section=chunk.section,
                    heading=chunk.heading,
                    token_count=actual_tokens,
                )
            )
    return final


def _chunk_meta(units: list[_Unit]) -> _Unit:
    """Метаданные чанка (все unit'ы в чанке имеют один контекст)."""
    return units[0]
