"""Transactional outbox для пайплайна индексации документов.

Инвариант: запись outbox создаётся в той же транзакции, что и смена статуса
документа. Поэтому «стадия завершена» и «следующая задача обязана быть
опубликована» — один атомарный факт, и промежуток между commit'ом статуса и
публикацией в брокер, в котором задача могла потеряться, не существует.

Доставка at-least-once: dispatcher публикует задачу и удаляет запись в одной
транзакции, поэтому падение между ``send_task`` и commit приводит лишь к
повторной публикации. Повтор безопасен, потому что каждая стадия идемпотентна
(guard по статусу документа в ``app/tasks/indexer.py``).
"""

import asyncio
from collections.abc import Sequence
import logging
from typing import Any, Optional
from uuid import UUID

from celery import shared_task
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskType
from app.db.session import SessionLocal
from app.models.phase2 import PipelineOutbox
from app.tasks.celery_app import app as celery_app
from app.tasks.tracker import record_task_enqueued

logger = logging.getLogger(__name__)

STAGE_TASK_PARSE = "tasks.parse_document"
STAGE_TASK_CHUNK = "tasks.chunk_document"
STAGE_TASK_EMBED = "tasks.embed_document"
STAGE_TASK_INDEX = "tasks.index_document"

_MAX_LAST_ERROR = 1000


async def enqueue_stage(
    session: AsyncSession,
    *,
    document_id: UUID,
    customer_id: UUID,
    task_name: str,
    payload: dict[str, Any],
) -> UUID:
    """Записать следующую стадию в outbox без commit'а.

    Коммит делает вызывающий — вместе со сменой статуса документа, иначе
    атомарность инварианта не выполняется.
    """
    entry = PipelineOutbox(
        customer_id=customer_id,
        document_id=document_id,
        task_name=task_name,
        payload=payload,
        # Пайплайн линейный: на документ одновременно приходится ровно одна
        # следующая задача. Запись удаляется после доставки, поэтому ключ
        # освобождается для следующего прохода (например, после retry).
        dedup_key=f"{document_id}:{task_name}",
    )
    session.add(entry)
    await session.flush()
    return entry.id


async def clear_pending_outbox(session: AsyncSession, *, document_id: UUID) -> None:
    """Снять неотправленные записи документа (пайплайн откатывается назад)."""
    await session.execute(
        delete(PipelineOutbox).where(PipelineOutbox.document_id == document_id)
    )
    await session.flush()


async def dispatch_entries(
    session: AsyncSession, entry_ids: Sequence[Optional[UUID]]
) -> int:
    """Опубликовать указанные записи outbox и удалить их. Никогда не бросает.

    Ошибка публикации оставляет запись на месте (с ``attempts``/``last_error``),
    чтобы её доставил следующий тик beat. Ошибка БД откатывает транзакцию.
    """
    ids = [entry_id for entry_id in entry_ids if entry_id is not None]
    if not ids:
        return 0

    dispatched = 0
    try:
        rows = (
            (
                await session.execute(
                    select(PipelineOutbox)
                    .where(PipelineOutbox.id.in_(ids))
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )

        for row in rows:
            try:
                async_result = celery_app.send_task(
                    row.task_name, kwargs=dict(row.payload)
                )
            except Exception as exc:
                row.attempts += 1
                row.last_error = str(exc)[:_MAX_LAST_ERROR]
                logger.warning(
                    "Outbox publish failed for %s (document %s, attempt %d): %s",
                    row.task_name,
                    row.document_id,
                    row.attempts,
                    exc,
                )
                continue

            await record_task_enqueued(
                task_id=async_result.id,
                type=TaskType.DOCUMENT_INDEXING,
                customer_id=row.customer_id,
                resource_id=str(row.document_id),
            )
            await session.delete(row)
            dispatched += 1

        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Outbox dispatch failed for entries %s", ids)

    return dispatched


async def dispatch_pending_outbox(limit: int = 100) -> int:
    """Доставить накопившиеся неотправленные записи (вызывается из beat)."""
    async with SessionLocal() as session:
        try:
            ids = list(
                (
                    await session.execute(
                        select(PipelineOutbox.id)
                        .order_by(PipelineOutbox.created_at)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        except Exception:
            await session.rollback()
            logger.exception("Failed to read pending outbox entries")
            return 0

        return await dispatch_entries(session, ids)


@shared_task(name="tasks.dispatch_pipeline_outbox")
def dispatch_pipeline_outbox() -> int:
    return asyncio.run(dispatch_pending_outbox())
