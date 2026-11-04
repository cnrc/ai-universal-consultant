import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


def get_chunking_version(
    chunk_size: int | None = None, overlap: int | None = None
) -> str:
    cs = chunk_size or settings.KNOWLEDGE_CHUNK_SIZE
    ov = overlap or settings.KNOWLEDGE_CHUNK_OVERLAP
    return f"{settings.CHUNKING_VERSION}-cs{cs}-ov{ov}"


def chunk_text(
    text: str,
    chunk_size: int = 1000,
    overlap: int = 200,
) -> list[str]:
    if not text:
        return []

    if chunk_size <= 0:
        raise ValueError("chunk_size должен быть положительным")
    if overlap < 0:
        raise ValueError("overlap не может быть отрицательным")
    if overlap >= chunk_size:
        raise ValueError("overlap должен быть меньше chunk_size")

    chunks: list[str] = []
    start = 0
    text_length = len(text)

    while start < text_length:
        end = min(start + chunk_size, text_length)

        if end < text_length:
            split_at = _find_split_boundary(text, start, end)
            # Граница внутри зоны перекрытия (split_at - start <= overlap) не
            # даёт прогресса: start = end - overlap вернулся бы на то же
            # место, и цикл бесконечно копил бы одинаковые чанки до OOM.
            # Тогда режем жёстко по chunk_size.
            if split_at is not None and split_at - start > overlap:
                end = split_at

        chunk = text[start:end]
        if chunk:
            chunks.append(chunk)

        if end >= text_length:
            break

        start = end - overlap
        if start < 0:
            start = 0

    return chunks


def _find_split_boundary(text: str, start: int, end: int) -> int | None:
    segment = text[start:end]
    for sep in ("\n\n", "\n", ". ", "! ", "? ", " ", ","):
        idx = segment.rfind(sep)
        if idx != -1:
            return start + idx + len(sep)
    return None
