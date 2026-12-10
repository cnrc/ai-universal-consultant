from enum import StrEnum


class TaskStatus(StrEnum):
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
    VALIDATE = "validate"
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
    VALIDATION_FAILED = "validation_failed"
    IMPORT_NOT_FOUND = "import_not_found"
    IMPORT_FILE_MISSING = "import_file_missing"


class PriceImportState(StrEnum):
    """Жизненный цикл сессии импорта прайса (таблица price_import).

    previewed — файл загружен, разобран и провалидирован, в БД прайса ничего
                не изменено; ждём подтверждения пользователя;
    confirmed — пользователь подтвердил, задача поставлена в очередь imports
                (статус самой задачи — в background_task: pending/processing);
    completed — данные записаны одной транзакцией;
    failed    — импорт не выполнен, данные прайса не изменены (можно повторить
                подтверждение).
    """

    PREVIEWED = "previewed"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    FAILED = "failed"


class PriceImportErrorCode(StrEnum):
    """Коды ошибок импорта прайса: файловые и построчные."""

    # Уровень файла
    UNSUPPORTED_FORMAT = "unsupported_format"
    FILE_TOO_LARGE = "file_too_large"
    INVALID_FILE = "invalid_file"
    EMPTY_FILE = "empty_file"
    TOO_MANY_ROWS = "too_many_rows"
    MISSING_COLUMN = "missing_column"
    DUPLICATE_COLUMN = "duplicate_column"
    # Уровень строки
    MISSING_FIELD = "missing_field"
    UNKNOWN_ROW_TYPE = "unknown_row_type"
    INVALID_PRICE = "invalid_price"
    INVALID_VALUE = "invalid_value"
    VALUE_TOO_LONG = "value_too_long"
    DUPLICATE_KEY = "duplicate_key"


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PARSING = "parsing"
    PARSED = "parsed"
    CHUNKING = "chunking"
    CHUNKED = "chunked"
    EMBEDDING = "embedding"
    EMBEDDED = "embedded"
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


def to_task_status(celery_state: str) -> TaskStatus:
    return CELERY_STATE_TO_TASK_STATUS.get(celery_state, TaskStatus.PENDING)


TASK_STATUS_VALUES = tuple(TaskStatus.__members__.values())

CELERY_STATE_TO_TASK_STATUS: dict[str, "TaskStatus"] = {
    "PENDING": TaskStatus.PENDING,
    "RECEIVED": TaskStatus.PENDING,
    "STARTED": TaskStatus.PROCESSING,
    "PROGRESS": TaskStatus.PROCESSING,
    "RETRY": TaskStatus.PENDING,
    "SUCCESS": TaskStatus.COMPLETED,
    "FAILURE": TaskStatus.FAILED,
    "REVOKED": TaskStatus.FAILED,
}


class UserStatus(StrEnum):
    """Состояние учётной записи сотрудника организации (таблица user).

    invited  — приглашение выдано, пароль ещё не установлен, войти нельзя;
    active   — пароль установлен, доступ разрешён;
    disabled — доступ отключён администратором, JWT не выдаётся и не
               принимается.
    """

    INVITED = "invited"
    ACTIVE = "active"
    DISABLED = "disabled"


class TelegramLinkStatus(StrEnum):
    """Состояние привязки Telegram-контакта менеджера.

    Сама привязка (подтверждение через бота) вне текущей задачи — здесь
    зафиксировано только состояние, на которое обопрётся будущий linking.

    unlinked — Telegram-контакт не указан;
    pending  — указан username, подтверждение через бота ещё не выполнено;
    linked   — подтверждено, известен telegram_user_id.
    """

    UNLINKED = "unlinked"
    PENDING = "pending"
    LINKED = "linked"
