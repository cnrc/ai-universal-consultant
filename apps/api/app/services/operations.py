"""Единый обзор фоновых операций организации для центра задач в админке.

Документы берутся из ``knowledge_document`` (там живёт актуальный этап и
счётчики чанков), а не из ``background_task``: на один документ приходится
несколько строк BackgroundTask (по одной на стадию + агрегатная), и список
из них был бы шумным. Остальные типы (импорт прайса) — из ``background_task``.

Краткая история результата: завершённые за ``HISTORY_DAYS`` дней операции
остаются в ``recent`` (для документов — с итоговым числом чанков).
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence
from urllib.parse import unquote, urlparse
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DocumentStatus, TaskStatus, TaskType
from app.core.error_messages import public_error_message
from app.models.phase2 import KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.schemas.operations import OperationItem, OperationKind, OperationsOverview
from app.services.knowledge import pipeline

HISTORY_DAYS = 7
DEFAULT_RECENT_LIMIT = 20
_ACTIVE_TASK_STATUSES = ("pending", "processing")


def document_to_operation(doc: KnowledgeDocument) -> OperationItem:
    doc_status = DocumentStatus(doc.status)
    if doc_status == DocumentStatus.READY:
        status = TaskStatus.COMPLETED
    elif doc_status == DocumentStatus.FAILED:
        status = TaskStatus.FAILED
    elif doc_status == DocumentStatus.UPLOADED:
        status = TaskStatus.PENDING
    else:
        status = TaskStatus.PROCESSING

    stage = pipeline.failed_stage(doc.status, doc.error_code)
    if stage is None:
        stage = pipeline.display_stage(doc.status)

    has_chunks = doc.chunk_count > 0
    # Готовый документ: все фрагменты векторизованы. embedded_chunk_count
    # считает только текущий прогон (при пропуске векторизации он остаётся 0).
    current = (
        doc.chunk_count if status == TaskStatus.COMPLETED else doc.embedded_chunk_count
    )
    return OperationItem(
        id=f"doc:{doc.id}",
        kind=OperationKind.DOCUMENT_INDEXING,
        title=doc.file_name,
        status=status,
        stage=stage.value,
        progress_percent=pipeline.progress_percent(
            doc.status, doc.progress, doc.chunk_count, doc.embedded_chunk_count
        ),
        progress_current=current if has_chunks else None,
        progress_total=doc.chunk_count if has_chunks else None,
        error_code=doc.error_code,
        error_message=public_error_message(doc.error_code, doc.error_message),
        retryable=status == TaskStatus.FAILED,
        document_id=str(doc.id),
        started_at=doc.started_at,
        finished_at=doc.finished_at,
        updated_at=doc.updated_at,
    )


def _price_import_title(resource_id: Optional[str]) -> str:
    """«Импорт прайса: file.xlsx» — только имя файла, без query/подписи URL."""
    if not resource_id:
        return "Импорт прайса"
    try:
        name = unquote(urlparse(resource_id).path.rsplit("/", 1)[-1])
    except ValueError:
        name = ""
    name = name.strip()[:120]
    return f"Импорт прайса: {name}" if name else "Импорт прайса"


def task_to_operation(task: BackgroundTask) -> OperationItem:
    # Только price_import: resource_id тут — URL файла, наружу не отдаётся.
    return OperationItem(
        id=task.id,
        kind=OperationKind.PRICE_IMPORT,
        title=_price_import_title(task.resource_id),
        status=TaskStatus(task.status),
        stage=task.stage,
        progress_percent=task.progress,
        error_code=task.error_code,
        error_message=public_error_message(task.error_code, task.error_message),
        retryable=False,
        started_at=task.started_at,
        finished_at=task.finished_at,
        updated_at=task.updated_at,
    )


def compute_revision(items: Sequence[OperationItem]) -> str:
    """Стабильный хэш видимого состояния (не зависит от updated_at)."""
    raw = "|".join(
        f"{i.id}:{i.status}:{i.stage}:{i.progress_percent}:{i.progress_current}"
        f":{i.progress_total}:{i.error_code}"
        for i in items
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]  # noqa: S324


def _sort_key(item: OperationItem) -> datetime:
    return (
        item.finished_at or item.updated_at or datetime.min.replace(tzinfo=timezone.utc)
    )


class OperationsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def overview(
        self,
        customer_id: UUID,
        *,
        include_documents: bool = True,
        include_imports: bool = True,
        recent_limit: int = DEFAULT_RECENT_LIMIT,
    ) -> OperationsOverview:
        since = datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)
        active: list[OperationItem] = []
        recent: list[OperationItem] = []

        if include_documents:
            in_flight = [s.value for s in pipeline.IN_FLIGHT]
            docs = (
                (
                    await self.db.execute(
                        select(KnowledgeDocument).where(
                            KnowledgeDocument.customer_id == customer_id,
                            or_(
                                KnowledgeDocument.status.in_(in_flight),
                                KnowledgeDocument.status == DocumentStatus.FAILED.value,
                                (KnowledgeDocument.status == DocumentStatus.READY.value)
                                & (KnowledgeDocument.finished_at >= since),
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for doc in docs:
                op = document_to_operation(doc)
                (active if op.status in _active_statuses() else recent).append(op)

        if include_imports:
            tasks = (
                (
                    await self.db.execute(
                        select(BackgroundTask)
                        .where(
                            BackgroundTask.customer_id == customer_id,
                            BackgroundTask.type == TaskType.PRICE_IMPORT.value,
                            or_(
                                BackgroundTask.status.in_(_ACTIVE_TASK_STATUSES),
                                BackgroundTask.created_at >= since,
                            ),
                        )
                        .order_by(BackgroundTask.created_at.desc())
                        .limit(100)
                    )
                )
                .scalars()
                .all()
            )
            for task in tasks:
                op = task_to_operation(task)
                (active if op.status in _active_statuses() else recent).append(op)

        active.sort(key=_sort_key, reverse=True)
        recent.sort(key=_sort_key, reverse=True)
        recent = recent[:recent_limit]
        return OperationsOverview(
            active=active,
            recent=recent,
            revision=compute_revision([*active, *recent]),
        )


def _active_statuses() -> tuple[TaskStatus, TaskStatus]:
    return (TaskStatus.PENDING, TaskStatus.PROCESSING)
