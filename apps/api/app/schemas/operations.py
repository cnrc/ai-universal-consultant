from datetime import datetime
from enum import StrEnum
from typing import Optional

from pydantic import BaseModel

from app.core.enums import TaskStatus


class OperationKind(StrEnum):
    DOCUMENT_INDEXING = "document_indexing"
    PRICE_IMPORT = "price_import"


class OperationItem(BaseModel):
    """Одна пользовательская фоновая операция в центре задач."""

    id: str
    kind: OperationKind
    title: str
    status: TaskStatus
    # Этап для UI: у документов — uploaded/parsing/chunking/embedding/indexing,
    # у остальных операций — стадия BackgroundTask.
    stage: Optional[str] = None
    progress_percent: int
    # Числовой прогресс «173 / 248 chunks» (только где он известен).
    progress_current: Optional[int] = None
    progress_total: Optional[int] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    # Есть ли у ошибки действие Retry (документы — да).
    retryable: bool = False
    # id документа для перехода на страницу Knowledge; для остальных — None.
    document_id: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class OperationsOverview(BaseModel):
    active: list[OperationItem]
    recent: list[OperationItem]
    # Хэш состояния: фронтенд сравнивает его, чтобы понять, что что-то
    # изменилось, и перезапрашивает связанные данные один раз, а не по таймеру.
    revision: str
