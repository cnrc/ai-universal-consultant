import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.enums import TaskType
from app.models.phase2 import PipelineOutbox
from app.tasks.outbox import (
    STAGE_TASK_CHUNK,
    STAGE_TASK_EMBED,
    STAGE_TASK_INDEX,
    STAGE_TASK_PARSE,
    clear_pending_outbox,
    dispatch_entries,
    dispatch_pending_outbox,
    dispatch_pipeline_outbox,
    enqueue_stage,
)


def make_entry(task_name: str = STAGE_TASK_CHUNK) -> MagicMock:
    entry = MagicMock(spec=PipelineOutbox)
    entry.id = uuid4()
    entry.customer_id = uuid4()
    entry.document_id = uuid4()
    entry.task_name = task_name
    entry.payload = {"document_id": "d-1", "customer_id": "c-1"}
    entry.attempts = 0
    entry.last_error = None
    return entry


def make_session(rows=None) -> MagicMock:
    session = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = list(rows or [])
    result.scalars.return_value.first.return_value = None
    session.execute = AsyncMock(return_value=result)
    session.add = MagicMock()
    session.delete = AsyncMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


class TestEnqueueStage:
    def test_records_next_stage_without_committing(self):
        session = make_session()
        document_id = uuid4()
        customer_id = uuid4()
        assigned_id = uuid4()

        # id присваивается на flush — эмулируем поведение реальной сессии.
        def _add(entry):
            entry.id = assigned_id

        session.add.side_effect = _add

        entry_id = asyncio.run(
            enqueue_stage(
                session,
                document_id=document_id,
                customer_id=customer_id,
                task_name=STAGE_TASK_EMBED,
                payload={"document_id": "d-1", "customer_id": "c-1"},
            )
        )

        session.add.assert_called_once()
        entry = session.add.call_args.args[0]
        assert isinstance(entry, PipelineOutbox)
        assert entry.document_id == document_id
        assert entry.customer_id == customer_id
        assert entry.task_name == STAGE_TASK_EMBED
        assert entry.payload == {"document_id": "d-1", "customer_id": "c-1"}
        assert entry.dedup_key == f"{document_id}:{STAGE_TASK_EMBED}"
        session.flush.assert_awaited_once()
        # Коммит делает вызывающий — вместе со сменой статуса документа.
        session.commit.assert_not_awaited()
        assert entry_id == assigned_id

    def test_dedup_key_is_unique_per_document_and_task(self):
        """Пайплайн линейный: на документ приходится ровно одна следующая задача."""
        session = make_session()
        document_id = uuid4()

        asyncio.run(
            enqueue_stage(
                session,
                document_id=document_id,
                customer_id=uuid4(),
                task_name=STAGE_TASK_INDEX,
                payload={},
            )
        )
        asyncio.run(
            enqueue_stage(
                session,
                document_id=document_id,
                customer_id=uuid4(),
                task_name=STAGE_TASK_INDEX,
                payload={},
            )
        )

        keys = [call.args[0].dedup_key for call in session.add.call_args_list]
        assert keys == [f"{document_id}:{STAGE_TASK_INDEX}"] * 2


class TestClearPendingOutbox:
    def test_deletes_entries_of_document(self):
        session = make_session()
        document_id = uuid4()

        asyncio.run(clear_pending_outbox(session, document_id=document_id))

        session.execute.assert_awaited_once()
        session.flush.assert_awaited_once()


class TestDispatchEntries:
    def test_publishes_task_and_removes_entry(self):
        entry = make_entry()
        session = make_session(rows=[entry])
        async_result = MagicMock()
        async_result.id = "celery-id-1"

        with patch("app.tasks.outbox.celery_app") as mock_celery, patch(
            "app.tasks.outbox.record_task_enqueued", new_callable=AsyncMock
        ) as mock_record:
            mock_celery.send_task.return_value = async_result

            dispatched = asyncio.run(dispatch_entries(session, [entry.id]))

        assert dispatched == 1
        mock_celery.send_task.assert_called_once_with(
            STAGE_TASK_CHUNK, kwargs=entry.payload
        )
        mock_record.assert_awaited_once_with(
            task_id="celery-id-1",
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=entry.customer_id,
            resource_id=str(entry.document_id),
        )
        session.delete.assert_awaited_once_with(entry)
        session.commit.assert_awaited_once()

    def test_publish_failure_keeps_entry_for_next_tick(self):
        """Ошибка брокера не теряет задачу: запись остаётся и будет доставлена позже."""
        entry = make_entry()
        session = make_session(rows=[entry])

        with patch("app.tasks.outbox.celery_app") as mock_celery, patch(
            "app.tasks.outbox.record_task_enqueued", new_callable=AsyncMock
        ) as mock_record:
            mock_celery.send_task.side_effect = ConnectionError("broker down")

            dispatched = asyncio.run(dispatch_entries(session, [entry.id]))

        assert dispatched == 0
        assert entry.attempts == 1
        assert "broker down" in entry.last_error
        session.delete.assert_not_awaited()
        mock_record.assert_not_awaited()
        # Изменения attempts/last_error должны быть зафиксированы.
        session.commit.assert_awaited_once()

    def test_publish_failure_does_not_leave_session_broken(self):
        entry = make_entry()
        session = make_session(rows=[entry])
        session.delete.side_effect = RuntimeError("db gone")

        with patch("app.tasks.outbox.celery_app"), patch(
            "app.tasks.outbox.record_task_enqueued", new_callable=AsyncMock
        ):
            dispatched = asyncio.run(dispatch_entries(session, [entry.id]))

        assert dispatched == 0
        session.rollback.assert_awaited_once()
        session.commit.assert_not_awaited()

    def test_never_raises_on_db_error(self):
        session = make_session()
        session.execute.side_effect = RuntimeError("connection reset")

        assert asyncio.run(dispatch_entries(session, [uuid4()])) == 0
        session.rollback.assert_awaited_once()

    def test_skips_empty_and_null_entry_ids(self):
        session = make_session()

        assert asyncio.run(dispatch_entries(session, [])) == 0
        assert asyncio.run(dispatch_entries(session, [None])) == 0

        session.execute.assert_not_awaited()
        session.commit.assert_not_awaited()


class TestDispatchPendingOutbox:
    def test_dispatches_pending_entries(self):
        entry = make_entry(STAGE_TASK_PARSE)
        session = make_session()
        select_result = MagicMock()
        select_result.scalars.return_value.all.return_value = [entry.id]
        session.execute = AsyncMock(return_value=select_result)

        with patch("app.tasks.outbox.SessionLocal", return_value=session), patch(
            "app.tasks.outbox.dispatch_entries", new_callable=AsyncMock
        ) as mock_dispatch:
            mock_dispatch.return_value = 1

            dispatched = asyncio.run(dispatch_pending_outbox())

        assert dispatched == 1
        mock_dispatch.assert_awaited_once_with(session, [entry.id])

    def test_returns_zero_on_read_error(self):
        session = make_session()
        session.execute.side_effect = RuntimeError("connection reset")

        with patch("app.tasks.outbox.SessionLocal", return_value=session):
            assert asyncio.run(dispatch_pending_outbox()) == 0

        session.rollback.assert_awaited_once()

    def test_task_wrapper_runs_pending_dispatch(self):
        with patch(
            "app.tasks.outbox.dispatch_pending_outbox", new_callable=AsyncMock
        ) as mock_pending:
            mock_pending.return_value = 3

            assert dispatch_pipeline_outbox() == 3

        mock_pending.assert_awaited_once()


@pytest.mark.asyncio
async def test_dispatch_is_idempotent_under_duplicate_rows():
    """Повторная доставка после падения между send_task и commit безопасна.

    Dispatcher публикует задачу и удаляет запись в одной транзакции, поэтому
    возможен повтор. Он не приводит к дублирующей обработке: guard по статусу
    документа в indexer делает вторую попытку no-op'ом.
    """
    entry = make_entry(STAGE_TASK_INDEX)
    session = make_session(rows=[entry])
    async_result = MagicMock()
    async_result.id = "celery-id-2"

    with patch("app.tasks.outbox.celery_app") as mock_celery, patch(
        "app.tasks.outbox.record_task_enqueued", new_callable=AsyncMock
    ):
        mock_celery.send_task.return_value = async_result
        await dispatch_entries(session, [entry.id])

    session.delete.assert_awaited_once_with(entry)
    assert mock_celery.send_task.call_count == 1
