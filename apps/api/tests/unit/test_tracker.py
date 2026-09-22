"""Юнит-тесты TaskTracker: mirror-ids и условная финализация child-строк.

Каждая stage-задача документа живёт в собственной строке BackgroundTask
(по своему Celery id) и параллельно обновляет агрегатную root-строку —
mirror_ids обеспечивают двойную запись start/progress/complete/fail.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.tasks.tracker import TaskTracker


def _make_tracker(task_id="child-1", mirror_ids=(), row=None):
    with patch("app.tasks.tracker.AsyncTaskRepository") as repo_cls:
        repo = repo_cls.return_value
        repo.get = AsyncMock(return_value=row)
        repo.create = AsyncMock(return_value=MagicMock(status="pending"))
        repo.mark_started = AsyncMock()
        repo.update_progress = AsyncMock()
        repo.mark_completed = AsyncMock()
        repo.mark_failed = AsyncMock()
        repo.mark_cancelled = AsyncMock()

        customer_id = uuid4()
        tracker = TaskTracker(
            session=MagicMock(),
            task_id=task_id,
            type=TaskType.DOCUMENT_INDEXING,
            customer_id=customer_id,
            resource_id="doc-1",
            mirror_ids=mirror_ids,
        )
    return tracker, repo, customer_id


async def test_start_updates_primary_and_mirror_rows():
    tracker, repo, _ = _make_tracker(mirror_ids=("root-1",))

    await tracker.start(TaskStage.CHUNK)

    repo.mark_started.assert_any_await("child-1", "chunk")
    repo.mark_started.assert_any_await("root-1", "chunk")
    assert repo.mark_started.await_count == 2


async def test_fail_updates_primary_and_mirror_rows():
    tracker, repo, _ = _make_tracker(mirror_ids=("root-1",))

    await tracker.fail(TaskErrorCode.UNEXPECTED_ERROR, "boom", TaskStage.CHUNK)

    repo.mark_failed.assert_any_await(
        "child-1", "unexpected_error", "boom", "chunk"
    )
    repo.mark_failed.assert_any_await("root-1", "unexpected_error", "boom", "chunk")
    assert repo.mark_failed.await_count == 2


async def test_mirror_ids_filtered_when_equal_empty_or_duplicate():
    tracker, _, _ = _make_tracker(
        task_id="child-1", mirror_ids=("", None, "child-1", "root-1", "root-1")
    )

    assert tracker._ids() == ("child-1", "root-1")


async def test_ensure_created_creates_missing_rows_for_all_ids():
    tracker, repo, customer_id = _make_tracker(mirror_ids=("root-1",))
    repo.get = AsyncMock(return_value=None)

    await tracker.ensure_created()

    assert repo.create.await_count == 2
    repo.create.assert_any_await(
        "child-1", TaskType.DOCUMENT_INDEXING, customer_id, "doc-1"
    )
    repo.create.assert_any_await(
        "root-1", TaskType.DOCUMENT_INDEXING, customer_id, "doc-1"
    )


async def test_complete_if_active_completes_pending_row():
    tracker, repo, _ = _make_tracker(row=MagicMock(status="pending"))

    await tracker.complete_if_active()

    repo.mark_completed.assert_awaited_once_with("child-1", None)


async def test_complete_if_active_completes_processing_row_with_stage():
    tracker, repo, _ = _make_tracker(row=MagicMock(status="processing"))

    await tracker.complete_if_active(TaskStage.INDEX)

    repo.mark_completed.assert_awaited_once_with("child-1", "index")


async def test_complete_if_active_keeps_failed_row():
    tracker, repo, _ = _make_tracker(row=MagicMock(status="failed"))

    await tracker.complete_if_active()

    repo.mark_completed.assert_not_awaited()


async def test_complete_if_active_keeps_cancelled_row():
    tracker, repo, _ = _make_tracker(row=MagicMock(status="cancelled"))

    await tracker.complete_if_active()

    repo.mark_completed.assert_not_awaited()


async def test_complete_if_active_creates_missing_row_then_completes():
    tracker, repo, _ = _make_tracker()
    repo.get = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value=MagicMock(status="pending"))

    await tracker.complete_if_active()

    repo.create.assert_awaited_once()
    repo.mark_completed.assert_awaited_once_with("child-1", None)
