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
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DocumentStatus, TaskStatus, TaskType
from app.core.error_messages import public_error_message
from app.models.phase2 import KnowledgeDocument
from app.models.pricing import PriceImport
from app.models.tasks import BackgroundTask
from app.schemas.operations import OperationItem, OperationKind, OperationsOverview
from app.services.knowledge import pipeline

HISTORY_DAYS = 7
DEFAULT_RECENT_LIMIT = 20
# Верхняя граница числа одновременно показываемых активных операций.
ACTIVE_LIMIT = 100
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


def _price_import_title(file_name: Optional[str]) -> str:
    """«Импорт прайса: file.xlsx»."""
    name = (file_name or "").strip()[:120]
    return f"Импорт прайса: {name}" if name else "Импорт прайса"


def task_to_operation(
    task: BackgroundTask, file_name: Optional[str] = None
) -> OperationItem:
    # Только price_import: resource_id — служебный id сессии импорта, наружу не отдаётся;
    # в заголовок попадает только имя загруженного файла.
    return OperationItem(
        id=task.id,
        kind=OperationKind.PRICE_IMPORT,
        title=_price_import_title(file_name),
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

    async def _import_file_names(
        self, customer_id: UUID, tasks: Sequence[BackgroundTask]
    ) -> dict[str, str]:
        """resource_id задачи (id сессии импорта) -> имя файла. Один запрос на все задачи."""
        ids: list[UUID] = []
        for t in tasks:
            try:
                ids.append(UUID(t.resource_id or ""))
            except ValueError:
                continue
        if not ids:
            return {}
        rows = await self.db.execute(
            select(PriceImport.id, PriceImport.file_name).where(
                PriceImport.customer_id == customer_id, PriceImport.id.in_(ids)
            )
        )
        return {str(i): name for i, name in rows.all()}

    async def overview(
        self,
        customer_id: UUID,
        *,
        include_documents: bool = True,
        include_imports: bool = True,
        recent_limit: int = DEFAULT_RECENT_LIMIT,
    ) -> OperationsOverview:
        """Активные и недавно завершённые операции.

        Окно истории (``HISTORY_DAYS``) и ``recent_limit`` применяются в SQL:
        со временем накапливаются сотни завершённых документов и задач, а
        грузить их все ради двадцати последних не нужно. Активные операции
        выбираются отдельным запросом без окна — их мало и они всегда нужны.
        """
        since = datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)
        active: list[OperationItem] = []
        recent: list[OperationItem] = []

        if include_documents:
            in_flight = [s.value for s in pipeline.IN_FLIGHT]
            # Момент завершения: у упавшего документа finished_at может быть
            # не заполнен, тогда берём время последнего изменения.
            doc_done_at = func.coalesce(
                KnowledgeDocument.finished_at, KnowledgeDocument.updated_at
            )
            active_docs = await self.db.execute(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.customer_id == customer_id,
                    KnowledgeDocument.status.in_(in_flight),
                )
                .order_by(KnowledgeDocument.updated_at.desc())
                .limit(ACTIVE_LIMIT)
            )
            recent_docs = await self.db.execute(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.customer_id == customer_id,
                    KnowledgeDocument.status.in_(
                        [DocumentStatus.READY.value, DocumentStatus.FAILED.value]
                    ),
                    doc_done_at >= since,
                )
                .order_by(doc_done_at.desc())
                .limit(recent_limit)
            )
            active += [document_to_operation(d) for d in active_docs.scalars().all()]
            recent += [document_to_operation(d) for d in recent_docs.scalars().all()]

        if include_imports:
            task_done_at = func.coalesce(
                BackgroundTask.finished_at,
                BackgroundTask.updated_at,
                BackgroundTask.created_at,
            )
            active_tasks = await self.db.execute(
                select(BackgroundTask)
                .where(
                    BackgroundTask.customer_id == customer_id,
                    BackgroundTask.type == TaskType.PRICE_IMPORT.value,
                    BackgroundTask.status.in_(_ACTIVE_TASK_STATUSES),
                )
                .order_by(BackgroundTask.created_at.desc())
                .limit(ACTIVE_LIMIT)
            )
            recent_tasks = await self.db.execute(
                select(BackgroundTask)
                .where(
                    BackgroundTask.customer_id == customer_id,
                    BackgroundTask.type == TaskType.PRICE_IMPORT.value,
                    BackgroundTask.status.notin_(_ACTIVE_TASK_STATUSES),
                    task_done_at >= since,
                )
                .order_by(task_done_at.desc())
                .limit(recent_limit)
            )
            active_rows = list(active_tasks.scalars().all())
            recent_rows = list(recent_tasks.scalars().all())
            names = await self._import_file_names(
                customer_id, [*active_rows, *recent_rows]
            )
            active += [
                task_to_operation(t, names.get(t.resource_id or ""))
                for t in active_rows
            ]
            recent += [
                task_to_operation(t, names.get(t.resource_id or ""))
                for t in recent_rows
            ]

        active.sort(key=_sort_key, reverse=True)
        # Каждый источник уже ограничен recent_limit; общий срез — после слияния.
        recent.sort(key=_sort_key, reverse=True)
        recent = recent[:recent_limit]
        return OperationsOverview(
            active=active,
            recent=recent,
            revision=compute_revision([*active, *recent]),
        )


def _active_statuses() -> tuple[TaskStatus, TaskStatus]:
    return (TaskStatus.PENDING, TaskStatus.PROCESSING)
