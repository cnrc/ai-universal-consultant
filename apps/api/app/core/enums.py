from enum import StrEnum


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskType(StrEnum):
    PRICE_IMPORT = "price_import"
    DOCUMENT_INDEXING = "document_indexing"
    NOTIFICATION_SEND = "notification_send"
    ORDER_NOTIFICATION = "order_notification"


class TaskStage(StrEnum):
    DOWNLOAD = "download"
    PARSE = "parse"
    IMPORT_ROWS = "import_rows"
    EXTRACT = "extract"
    CHUNK = "chunk"
    EMBED = "embed"
    INDEX = "index"
    SENDING = "sending"


class TaskErrorCode(StrEnum):
    FILE_TOO_LARGE = "file_too_large"
    UNSUPPORTED_FORMAT = "unsupported_format"
    DOWNLOAD_FAILED = "download_failed"
    PARSE_ERROR = "parse_error"
    EMBEDDING_FAILED = "embedding_failed"
    UNKNOWN_ROW_TYPE = "unknown_row_type"
    MISSING_FIELD = "missing_field"
    INVALID_PRICE = "invalid_price"
    DOCUMENT_NOT_FOUND = "document_not_found"
    NOTIFICATION_SEND_FAILED = "notification_send_failed"
    UNEXPECTED_ERROR = "unexpected_error"
    TASK_STUCK = "task_stuck"
    TENANT_SLOT_UNAVAILABLE = "tenant_slot_unavailable"


class DocumentStage(StrEnum):
    UPLOADED = "uploaded"
    PARSING = "parsing"
    PARSED = "parsed"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


class DocumentErrorCode(StrEnum):
    DOWNLOAD_FAILED = "download_failed"
    PARSE_ERROR = "parse_error"
    CHUNK_ERROR = "chunk_error"
    EMBEDDING_FAILED = "embedding_failed"
    INDEX_ERROR = "index_error"
    UNSUPPORTED_FORMAT = "unsupported_format"
    FILE_TOO_LARGE = "file_too_large"
    DOCUMENT_NOT_FOUND = "document_not_found"
    UNEXPECTED_ERROR = "unexpected_error"


def to_processing_status(celery_state: str) -> ProcessingStatus:
    return CELERY_STATE_TO_PROCESSING_STATUS.get(celery_state, ProcessingStatus.PENDING)


PROCESSING_STATUS_VALUES = tuple(ProcessingStatus.__members__.values())

CELERY_STATE_TO_PROCESSING_STATUS: dict[str, "ProcessingStatus"] = {
    "PENDING": ProcessingStatus.PENDING,
    "RECEIVED": ProcessingStatus.PENDING,
    "STARTED": ProcessingStatus.PROCESSING,
    "PROGRESS": ProcessingStatus.PROCESSING,
    "RETRY": ProcessingStatus.PENDING,
    "SUCCESS": ProcessingStatus.COMPLETED,
    "FAILURE": ProcessingStatus.FAILED,
    "REVOKED": ProcessingStatus.FAILED,
}
