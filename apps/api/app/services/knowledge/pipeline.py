"""Чистые функции представления document pipeline для API.

Здесь нет доступа к БД и сети: статус документа (источник истины на сервере)
переводится в стадию, прогресс и список допустимых действий. Фронтенд только
отображает результат и не вычисляет их по таймерам.
"""

from enum import StrEnum

from app.core.enums import DocumentErrorCode, DocumentStatus


class DocumentStage(StrEnum):
    """Этапы, которые видит пользователь (без промежуточных parsed/chunked/embedded)."""

    UPLOADED = "uploaded"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


class DocumentAction(StrEnum):
    RETRY = "retry"
    REPARSE = "reparse"
    REVECTORIZE = "revectorize"
    DELETE = "delete"
    VIEW_CONTENT = "view_content"


# Промежуточный статус показываем как ближайшую следующую стадию: документ
# уже разобран и ждёт, пока воркер возьмёт чанкинг, и т. д.
_STATUS_TO_STAGE: dict[DocumentStatus, DocumentStage] = {
    DocumentStatus.UPLOADED: DocumentStage.UPLOADED,
    DocumentStatus.PARSING: DocumentStage.PARSING,
    DocumentStatus.PARSED: DocumentStage.CHUNKING,
    DocumentStatus.CHUNKING: DocumentStage.CHUNKING,
    DocumentStatus.CHUNKED: DocumentStage.EMBEDDING,
    DocumentStatus.EMBEDDING: DocumentStage.EMBEDDING,
    DocumentStatus.EMBEDDED: DocumentStage.INDEXING,
    DocumentStatus.INDEXING: DocumentStage.INDEXING,
    DocumentStatus.READY: DocumentStage.READY,
    DocumentStatus.FAILED: DocumentStage.FAILED,
}

# Этап, на котором упал документ. Retry возобновляет именно его
# (см. _CODE_TO_STATUS в KnowledgeService).
_CODE_TO_FAILED_STAGE: dict[str, DocumentStage] = {
    DocumentErrorCode.DOWNLOAD_FAILED: DocumentStage.PARSING,
    DocumentErrorCode.UNSUPPORTED_FORMAT: DocumentStage.PARSING,
    DocumentErrorCode.FILE_TOO_LARGE: DocumentStage.PARSING,
    DocumentErrorCode.PARSE_ERROR: DocumentStage.PARSING,
    DocumentErrorCode.CHUNK_ERROR: DocumentStage.CHUNKING,
    DocumentErrorCode.EMBEDDING_FAILED: DocumentStage.EMBEDDING,
    DocumentErrorCode.INDEX_ERROR: DocumentStage.INDEXING,
}

IN_FLIGHT = frozenset(
    {
        DocumentStatus.UPLOADED,
        DocumentStatus.PARSING,
        DocumentStatus.PARSED,
        DocumentStatus.CHUNKING,
        DocumentStatus.CHUNKED,
        DocumentStatus.EMBEDDING,
        DocumentStatus.EMBEDDED,
        DocumentStatus.INDEXING,
    }
)

# Этап векторизации занимает диапазон прогресса 50..75 %.
_EMBED_FROM = 50
_EMBED_SPAN = 25


def display_stage(status: str) -> DocumentStage:
    return _STATUS_TO_STAGE[DocumentStatus(status)]


def failed_stage(status: str, error_code: str | None) -> DocumentStage | None:
    if DocumentStatus(status) != DocumentStatus.FAILED:
        return None
    return _CODE_TO_FAILED_STAGE.get(error_code or "")


def progress_percent(
    status: str, stored_progress: int, chunk_count: int, embedded_chunk_count: int
) -> int:
    """Процент готовности. Для векторизации уточняется по числу чанков."""
    if DocumentStatus(status) == DocumentStatus.EMBEDDING and chunk_count > 0:
        done = max(0, min(embedded_chunk_count, chunk_count))
        return _EMBED_FROM + (_EMBED_SPAN * done) // chunk_count
    return max(0, min(100, stored_progress))


def has_extracted_content(status: str, has_artifact: bool, has_parsed_at: bool) -> bool:
    """Извлечённый текст доступен, когда парсинг завершён и артефакт не устарел.

    ``parsed_at`` сбрасывается при Reparse, поэтому устаревший артефакт
    предыдущего прогона не показывается.
    """
    if not (has_artifact and has_parsed_at):
        return False
    return DocumentStatus(status) not in {
        DocumentStatus.UPLOADED,
        DocumentStatus.PARSING,
    }


def available_actions(
    status: str,
    *,
    chunk_count: int,
    error_code: str | None,
    content_available: bool,
) -> list[DocumentAction]:
    """Действия, которые сервер сейчас допускает для документа.

    Совпадает с проверками в ``KnowledgeService`` — UI не должен показывать
    кнопку, которая гарантированно вернёт 409.
    """
    doc_status = DocumentStatus(status)
    actions: list[DocumentAction] = []

    if doc_status == DocumentStatus.FAILED:
        actions.append(DocumentAction.RETRY)

    if doc_status in {DocumentStatus.READY, DocumentStatus.FAILED}:
        actions.append(DocumentAction.REPARSE)
        # Векторизировать заново можно, только пока чанки существуют:
        # после parse/chunk-ошибки их нет, и это решает Retry/Reparse.
        if chunk_count > 0:
            actions.append(DocumentAction.REVECTORIZE)

    if content_available:
        actions.append(DocumentAction.VIEW_CONTENT)

    actions.append(DocumentAction.DELETE)
    return actions
