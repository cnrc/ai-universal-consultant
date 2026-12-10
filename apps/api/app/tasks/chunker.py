import logging
import re
from dataclasses import dataclass

from app.core.config import settings

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_PAGE_MARKER_RE = re.compile(r"^\[Страница\s+(\d+)\]\s*$")
_LIST_ITEM_RE = re.compile(r"^(\s*(?:[-*+•]|\d+[.)])\s+)\S")
_TABLE_ROW_RE = re.compile(r"^.+\s\|\s.+$")
_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True, slots=True)
class TextChunk:
    content: str
    chunk_index: int
    page: int | None
    section: str | None
    heading: str | None
    token_count: int


@dataclass(slots=True)
class _Block:
    text: str
    page: int | None
    section: str | None
    heading: str | None
    kind: str  # paragraph | heading | list | table | page_marker


def count_tokens(text: str) -> int:
    if not text:
        return 0
    tokens = _TOKEN_RE.findall(text)
    if not tokens:
        return max(1, (len(text) + 3) // 4)
    total = 0
    for tok in tokens:
        # Длинные непрерывные токены (base64/хэши/URL) считаем по символам,
        # иначе занижаем размер и рискуем превысить лимит embedding.
        if len(tok) > 12:
            total += max(1, (len(tok) + 3) // 4)
        else:
            total += 1
    return total


def get_chunking_version(
    chunk_size: int | None = None, overlap: int | None = None
) -> str:
    cs = chunk_size or settings.KNOWLEDGE_CHUNK_SIZE
    ov = overlap or settings.KNOWLEDGE_CHUNK_OVERLAP
    return f"{settings.CHUNKING_VERSION}-cs{cs}-ov{ov}-tok"


def chunk_text(
    text: str,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[TextChunk]:
    """Разбивает текст на чанки с учётом структуры и лимита токенов.

    chunk_size/overlap задаются в токенах.
    """
    if not text:
        return []

    cs = chunk_size if chunk_size is not None else settings.KNOWLEDGE_CHUNK_SIZE
    ov = overlap if overlap is not None else settings.KNOWLEDGE_CHUNK_OVERLAP
    if cs <= 0:
        raise ValueError("chunk_size должен быть положительным")
    if ov < 0:
        raise ValueError("overlap не может быть отрицательным")
    if ov >= cs:
        raise ValueError("overlap должен быть меньше chunk_size")

    blocks = _split_into_blocks(text)
    if not blocks:
        return []

    units = _blocks_to_units(blocks, cs)
    return _pack_units(units, cs, ov)


def _split_into_blocks(text: str) -> list[_Block]:
    lines = text.split("\n")
    blocks: list[_Block] = []
    paragraph_lines: list[str] = []
    table_lines: list[str] = []
    list_lines: list[str] = []

    current_page: int | None = None
    active_headings: dict[int, str] = {}

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        if not paragraph_lines:
            return
        content = "\n".join(paragraph_lines).strip()
        paragraph_lines = []
        if not content:
            return
        section, heading = _current_section_heading(active_headings)
        blocks.append(
            _Block(
                text=content,
                page=current_page,
                section=section,
                heading=heading,
                kind="paragraph",
            )
        )

    def flush_table() -> None:
        nonlocal table_lines
        if not table_lines:
            return
        content = "\n".join(table_lines).strip()
        table_lines = []
        if not content:
            return
        section, heading = _current_section_heading(active_headings)
        blocks.append(
            _Block(
                text=content,
                page=current_page,
                section=section,
                heading=heading,
                kind="table",
            )
        )

    def flush_list() -> None:
        nonlocal list_lines
        if not list_lines:
            return
        content = "\n".join(list_lines).strip()
        list_lines = []
        if not content:
            return
        section, heading = _current_section_heading(active_headings)
        blocks.append(
            _Block(
                text=content,
                page=current_page,
                section=section,
                heading=heading,
                kind="list",
            )
        )

    def flush_all() -> None:
        flush_paragraph()
        flush_table()
        flush_list()

    for raw_line in lines:
        line = raw_line.rstrip()
        stripped = line.strip()

        if not stripped:
            flush_all()
            continue

        page_match = _PAGE_MARKER_RE.match(stripped)
        if page_match:
            flush_all()
            current_page = int(page_match.group(1))
            # Маркер страницы сохраняем как контекстный блок нулевой длины по смыслу,
            # но не добавляем в контент чанков отдельно.
            continue

        heading_match = _HEADING_RE.match(stripped)
        if heading_match:
            flush_all()
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            active_headings[level] = heading_text
            for deeper in [key for key in active_headings if key > level]:
                del active_headings[deeper]
            section, heading = _current_section_heading(active_headings)
            blocks.append(
                _Block(
                    text=stripped,
                    page=current_page,
                    section=section,
                    heading=heading,
                    kind="heading",
                )
            )
            continue

        if _TABLE_ROW_RE.match(stripped):
            flush_paragraph()
            flush_list()
            table_lines.append(stripped)
            continue

        if _LIST_ITEM_RE.match(line):
            flush_paragraph()
            flush_table()
            list_lines.append(stripped)
            continue

        flush_table()
        flush_list()
        paragraph_lines.append(stripped)

    flush_all()
    return blocks


def _current_section_heading(
    active_headings: dict[int, str],
) -> tuple[str | None, str | None]:
    if not active_headings:
        return None, None
    ordered = [active_headings[level] for level in sorted(active_headings)]
    heading = ordered[-1]
    section = " > ".join(ordered)
    return section, heading


def _blocks_to_units(blocks: list[_Block], chunk_size: int) -> list[_Block]:
    units: list[_Block] = []
    for block in blocks:
        if count_tokens(block.text) <= chunk_size:
            units.append(block)
            continue
        units.extend(_split_large_block(block, chunk_size))
    return units


def _split_large_block(block: _Block, chunk_size: int) -> list[_Block]:
    parts = _split_text_to_fit(block.text, chunk_size)
    return [
        _Block(
            text=part,
            page=block.page,
            section=block.section,
            heading=block.heading,
            kind=block.kind,
        )
        for part in parts
        if part.strip()
    ]


def _split_text_to_fit(text: str, chunk_size: int) -> list[str]:
    # Сначала пытаемся сохранить абзацы/строки, затем предложения, затем слова.
    candidates = _split_by_paragraphs_and_lines(text)
    pieces: list[str] = []
    for candidate in candidates:
        if count_tokens(candidate) <= chunk_size:
            pieces.append(candidate)
        else:
            pieces.extend(_split_by_sentences(candidate, chunk_size))
    if not pieces:
        pieces = [text]
    return _merge_small_pieces(pieces, chunk_size)


def _split_by_paragraphs_and_lines(text: str) -> list[str]:
    result: list[str] = []
    for paragraph in re.split(r"\n\n+", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
        if len(lines) > 1:
            result.extend(lines)
        else:
            result.append(paragraph)
    return result or [text.strip()]


def _split_by_sentences(text: str, chunk_size: int) -> list[str]:
    sentences = [s.strip() for s in _SENTENCE_END_RE.split(text) if s.strip()]
    if len(sentences) <= 1:
        return _split_by_words(text, chunk_size)
    out: list[str] = []
    for sentence in sentences:
        if count_tokens(sentence) <= chunk_size:
            out.append(sentence)
        else:
            out.extend(_split_by_words(sentence, chunk_size))
    return out


def _split_by_words(text: str, chunk_size: int) -> list[str]:
    words = text.split()
    if not words:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for word in words:
        word_tokens = count_tokens(word)
        if current and current_tokens + word_tokens > chunk_size:
            chunks.append(" ".join(current))
            current = [word]
            current_tokens = word_tokens
            continue
        if not current and word_tokens > chunk_size:
            # Крайний случай: одно "слово" больше лимита. Режем по символам
            # детерминированно, чтобы не потерять контент и не зациклиться.
            chunks.extend(_split_long_token(word, chunk_size))
            current = []
            current_tokens = 0
            continue
        current.append(word)
        current_tokens += word_tokens
    if current:
        chunks.append(" ".join(current))
    return chunks or [text]


def _split_unit_by_tokens(unit: _Block, max_tokens: int) -> tuple[_Block | None, _Block | None]:
    words = unit.text.split()
    if len(words) <= 1:
        return None, None
    head_words: list[str] = []
    total = 0
    for word in words:
        wt = count_tokens(word)
        if head_words and total + wt > max_tokens:
            break
        head_words.append(word)
        total += wt
        if total >= max_tokens:
            break
    if not head_words or len(head_words) == len(words):
        return None, None
    head = " ".join(head_words).strip()
    tail = " ".join(words[len(head_words):]).strip()
    if not head or not tail:
        return None, None
    return (
        _Block(text=head, page=unit.page, section=unit.section, heading=unit.heading, kind=unit.kind),
        _Block(text=tail, page=unit.page, section=unit.section, heading=unit.heading, kind=unit.kind),
    )


def _split_long_token(token: str, chunk_size: int) -> list[str]:
    # Режем длинный непрерывный токен так, чтобы каждая часть укладывалась в лимит.
    parts: list[str] = []
    start = 0
    while start < len(token):
        # Грубая верхняя граница, затем ужимаем по фактическому count_tokens.
        end = min(len(token), start + max(1, chunk_size * 4))
        piece = token[start:end]
        while piece and count_tokens(piece) > chunk_size:
            end -= max(1, (end - start) // 4)
            piece = token[start:end]
        if not piece:
            piece = token[start : start + 1]
            end = start + 1
        # Пытаемся расширить, если осталось место.
        while end < len(token):
            nxt = token[start : end + 1]
            if count_tokens(nxt) > chunk_size:
                break
            end += 1
            piece = nxt
        parts.append(piece)
        start = end
    return parts or [token]


def _merge_small_pieces(pieces: list[str], chunk_size: int) -> list[str]:
    merged: list[str] = []
    current = ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        candidate = f"{current}\n{piece}" if current else piece
        if current and count_tokens(candidate) > chunk_size:
            merged.append(current)
            current = piece
        else:
            current = candidate
    if current:
        merged.append(current)
    return merged


def _pack_units(units: list[_Block], chunk_size: int, overlap: int) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    current: list[_Block] = []
    current_tokens = 0
    index = 0
    last_flushed: list[_Block] = []

    def flush() -> None:
        nonlocal current, current_tokens, index, last_flushed
        if not current:
            return
        prev = list(current)
        content = _render_units(current)
        token_count = count_tokens(content)
        # Гарантируем ограничение размера итогового чанка.
        if token_count > chunk_size:
            for part in _split_text_to_fit(content, chunk_size):
                part = part.strip()
                if not part:
                    continue
                meta = _chunk_meta(current)
                chunks.append(
                    TextChunk(
                        content=part,
                        chunk_index=index,
                        page=meta.page,
                        section=meta.section,
                        heading=meta.heading,
                        token_count=count_tokens(part),
                    )
                )
                index += 1
            last_flushed = prev
            current = []
            current_tokens = 0
            return
        meta = _chunk_meta(current)
        chunks.append(
            TextChunk(
                content=content,
                chunk_index=index,
                page=meta.page,
                section=meta.section,
                heading=meta.heading,
                token_count=token_count,
            )
        )
        index += 1
        last_flushed = prev
        current = []
        current_tokens = 0

    def preload_overlap(next_page: int | None) -> None:
        nonlocal current, current_tokens
        if overlap <= 0 or not last_flushed:
            current = []
            current_tokens = 0
            return
        overlap_units = _take_overlap_units(last_flushed, overlap)
        overlap_units = [
            u
            for u in overlap_units
            if next_page is None or u.page is None or u.page == next_page
        ]
        current = overlap_units
        current_tokens = count_tokens(_render_units(current)) if current else 0
        if current_tokens >= chunk_size:
            current = []
            current_tokens = 0

    i = 0
    while i < len(units):
        unit = units[i]
        unit_tokens = count_tokens(unit.text)

        # Не смешиваем страницы в одном чанке: иначе теряем происхождение.
        if current:
            current_page = _chunk_meta(current).page
            if (
                unit.page is not None
                and current_page is not None
                and unit.page != current_page
            ):
                flush()
                continue

        if not current:
            preload_overlap(unit.page)
            if current:
                separator_tokens = 1
                candidate_tokens = current_tokens + separator_tokens + unit_tokens
                if candidate_tokens <= chunk_size:
                    current.append(unit)
                    current_tokens = candidate_tokens
                    i += 1
                    if current_tokens >= chunk_size:
                        flush()
                    continue
                # overlap + unit не помещается целиком — берём часть unit, остаток вернём.
                available = chunk_size - current_tokens - separator_tokens
                if available > 0:
                    head, tail = _split_unit_by_tokens(unit, available)
                    if head is not None and tail is not None:
                        current.append(head)
                        current_tokens = count_tokens(_render_units(current))
                        units[i] = tail
                        flush()
                        continue
                # overlap слишком большой — сбрасываем overlap.
                current = []
                current_tokens = 0
            current = [unit]
            current_tokens = unit_tokens
            i += 1
            if current_tokens >= chunk_size:
                flush()
            continue

        separator_tokens = 1  # перенос строки между блоками
        if current_tokens + separator_tokens + unit_tokens <= chunk_size:
            current.append(unit)
            current_tokens += separator_tokens + unit_tokens
            i += 1
            continue

        # Закрываем текущий чанк; overlap подхватится на следующей итерации.
        flush()
        continue

    flush()
    # Перенумеруем на случай flush-разбиения.
    return [
        TextChunk(
            content=c.content,
            chunk_index=i,
            page=c.page,
            section=c.section,
            heading=c.heading,
            token_count=c.token_count,
        )
        for i, c in enumerate(chunks)
    ]


def _take_overlap_units(units: list[_Block], overlap_tokens: int) -> list[_Block]:
    selected: list[_Block] = []
    total = 0
    for unit in reversed(units):
        # Не тащим heading как overlap-контекст отдельно; он и так будет в section.
        if unit.kind == "heading":
            continue
        unit_tokens = count_tokens(unit.text)
        if selected and total + unit_tokens > overlap_tokens:
            break
        selected.insert(0, unit)
        total += unit_tokens
        if total >= overlap_tokens:
            break

    # Если последний добавленный блок превысил бюджет overlap, берём только его хвост.
    if selected and total > overlap_tokens:
        tail = _tail_by_tokens(selected[0].text, overlap_tokens)
        if tail:
            selected[0] = _Block(
                text=tail,
                page=selected[0].page,
                section=selected[0].section,
                heading=selected[0].heading,
                kind=selected[0].kind,
            )
        else:
            selected = []
    return selected


def _tail_by_tokens(text: str, max_tokens: int) -> str:
    words = text.split()
    if not words:
        return ""
    selected: list[str] = []
    total = 0
    for word in reversed(words):
        wt = count_tokens(word)
        if selected and total + wt > max_tokens:
            break
        selected.insert(0, word)
        total += wt
        if total >= max_tokens:
            break
    return " ".join(selected).strip()


def _render_units(units: list[_Block]) -> str:
    parts: list[str] = []
    seen_headings: set[str] = set()
    for unit in units:
        text = unit.text.strip()
        if not text:
            continue
        if unit.kind == "heading":
            if text in seen_headings:
                continue
            seen_headings.add(text)
        parts.append(text)
    return "\n\n".join(parts).strip()


def _chunk_meta(units: list[_Block]) -> _Block:
    for unit in units:
        if unit.kind != "heading":
            return unit
    return units[0]
