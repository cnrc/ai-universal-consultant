"""Юнит-тесты реконсайлера зависших фоновых задач.

Покрывают логику _reconcile / reconcile_stale_background_tasks без Postgres:
- зависшая задача DOCUMENT_INDEXING, чья стадия совпадает с текущим статусом
  документа, помечается failed + документу ставится failed;
- зависшая задача НЕ трогает документ, если тот ушёл дальше этой стадии
  (ready) или работает уже другая стадия (регрессия: утечка child-строки
  приводила к откату готового документа в failed);
- документ не трогается при stage=NULL или значении вне TaskStage;
- задачи других типов помечаются failed, но документ не трогается;
- слот тенанта освобождается для каждой зависшей строки независимо от
  решения по документу;
- пустой результат не вызывает mark_failed;
- порог "зависания" берётся из CELERY_TASK_STALE_TIMEOUT.
"""

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.enums import (
    DocumentErrorCode,
    DocumentStatus,
    TaskErrorCode,
    TaskStage,
    TaskType,
)
from app.tasks.reconcile import _reconcile, reconcile_stale_background_tasks


def _make_stale(
    task_id: str,
    type_: str = TaskType.DOCUMENT_INDEXING.value,
    resource_id=None,
    stage="embed",
):
    t = MagicMock()
    t.id = task_id
    t.type = type_
    t.resource_id = resource_id
    t.stage = stage
    return t


def _make_doc(status: str):
    doc = MagicMock()
    doc.status = status
    doc.error_code = None
    doc.error_message = None
    doc.finished_at = None
    doc.customer_id = uuid4()
    return doc


def _make_session(doc=None):
    session = AsyncMock()
    session.get = AsyncMock(return_value=doc)
    session.commit = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


def _patch(session, repo, timeout=3600):
    stack = ExitStack()
    stack.enter_context(patch("app.tasks.reconcile.SessionLocal", return_value=session))
    stack.enter_context(
        patch("app.tasks.reconcile.AsyncTaskRepository", return_value=repo)
    )
    stack.enter_context(
        patch("app.core.config.settings.CELERY_TASK_STALE_TIMEOUT", timeout)
    )
    return stack


def _repo_with(stale):
    repo = MagicMock()
    repo.find_stale_processing = AsyncMock(return_value=stale)
    repo.mark_failed = AsyncMock()
    return repo


async def test_stale_document_indexing_marked_failed_and_doc_updated():
    doc = _make_doc(DocumentStatus.EMBEDDING.value)
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()))])

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 1
    repo.mark_failed.assert_awaited_once_with(
        task_id="t1",
        error_code=TaskErrorCode.TASK_STUCK.value,
        error_message="Задача зависла в processing (timeout)",
        stage="embed",
    )
    # документ должен быть переведён в failed (регрессия на doc.status == "failed")
    assert doc.status == DocumentStatus.FAILED.value
    assert doc.error_code == DocumentErrorCode.EMBEDDING_FAILED.value
    assert doc.error_message == "Task staled"
    assert isinstance(doc.finished_at, datetime)
    session.commit.assert_awaited_once()


async def test_non_indexing_stale_marked_failed_without_loading_doc():
    session = _make_session(doc=None)
    repo = MagicMock()
    repo.find_stale_processing = AsyncMock(
        return_value=[
            _make_stale("t2", type_=TaskType.PRICE_IMPORT.value, resource_id="d2")
        ]
    )
    repo.mark_failed = AsyncMock()

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 1
    repo.mark_failed.assert_awaited_once()
    # для не-DOCUMENT_INDEXING документ не загружается и не трогается
    session.get.assert_not_awaited()


async def test_no_stale_returns_zero():
    session = _make_session()
    repo = MagicMock()
    repo.find_stale_processing = AsyncMock(return_value=[])
    repo.mark_failed = AsyncMock()

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 0
    repo.mark_failed.assert_not_awaited()
    session.commit.assert_awaited_once()


async def test_threshold_uses_stale_timeout_setting():
    session = _make_session()
    repo = MagicMock()
    captured = {}

    async def _capture(before):
        captured["before"] = before
        return []

    repo.find_stale_processing = AsyncMock(side_effect=_capture)

    with _patch(session, repo, timeout=600):
        await _reconcile()

    now = datetime.now(timezone.utc)
    expected = now - timedelta(seconds=600)
    assert (
        expected - timedelta(seconds=2)
        <= captured["before"]
        <= expected + timedelta(seconds=2)
    )


def test_celery_task_entrypoint_runs_reconcile():
    doc = _make_doc(DocumentStatus.EMBEDDING.value)
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()))])

    with _patch(session, repo):
        result = reconcile_stale_background_tasks()

    assert result == 1
    repo.mark_failed.assert_awaited_once()
    assert doc.status == DocumentStatus.FAILED.value


async def test_force_release_per_stale_task_owner():
    """Каждая stale-строка force-released по своему owner_id (Celery id).

    Root- и child-строки снимаются независимо: capacity снимается только
    если эта конкретная задача держала слот; нет owner-ключа → no-op.
    """
    doc = _make_doc(DocumentStatus.EMBEDDING.value)
    session = _make_session(doc)
    repo = _repo_with(
        [
            _make_stale("root-1", resource_id=str(uuid4())),
            _make_stale("child-1", resource_id=str(uuid4())),
        ]
    )

    with (
        _patch(session, repo),
        patch(
            "app.tasks.reconcile.force_release_tenant_slot",
            new_callable=AsyncMock,
            return_value=True,
        ) as mock_release,
    ):
        count = await _reconcile()

    assert count == 2
    assert repo.mark_failed.await_count == 2
    assert mock_release.await_count == 2
    owner_ids = {c.kwargs["owner_id"] for c in mock_release.await_args_list}
    assert owner_ids == {"root-1", "child-1"}
    for c in mock_release.await_args_list:
        assert c.kwargs["customer_id"] == str(doc.customer_id)


@pytest.mark.parametrize(
    ("doc_status", "stage", "expected_code"),
    [
        (
            DocumentStatus.PARSING.value,
            TaskStage.PARSE.value,
            DocumentErrorCode.PARSE_ERROR,
        ),
        (
            DocumentStatus.CHUNKING.value,
            TaskStage.CHUNK.value,
            DocumentErrorCode.CHUNK_ERROR,
        ),
        (
            DocumentStatus.EMBEDDING.value,
            TaskStage.EMBED.value,
            DocumentErrorCode.EMBEDDING_FAILED,
        ),
        (
            DocumentStatus.INDEXING.value,
            TaskStage.INDEX.value,
            DocumentErrorCode.INDEX_ERROR,
        ),
    ],
)
async def test_matching_stage_fails_document(doc_status, stage, expected_code):
    """Зависшая задача валит документ, только если совпадает с его активной стадией."""
    doc = _make_doc(doc_status)
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()), stage=stage)])

    with _patch(session, repo):
        await _reconcile()

    assert doc.status == DocumentStatus.FAILED.value
    assert doc.error_code == expected_code
    assert doc.error_message == "Task staled"
    assert isinstance(doc.finished_at, datetime)


@pytest.mark.parametrize(
    "doc_status",
    [
        DocumentStatus.READY.value,
        DocumentStatus.FAILED.value,
        DocumentStatus.UPLOADED.value,
        DocumentStatus.PARSED.value,
        DocumentStatus.CHUNKED.value,
        DocumentStatus.EMBEDDED.value,
    ],
)
async def test_stale_task_does_not_touch_document_that_left_the_stage(doc_status):
    """Регрессия: утечка child-строки не должна откатывать документ в failed.

    Стадия успешно завершилась и пайплайн ушёл дальше, но строка задачи
    осталась processing (ошибка в _complete_child_task_row глотается). Через
    timeout reconcile помечал строку, а вместе с ней и готовый документ.
    """
    doc = _make_doc(doc_status)
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()), stage="embed")])

    with (
        _patch(session, repo),
        patch(
            "app.tasks.reconcile.force_release_tenant_slot",
            new_callable=AsyncMock,
            return_value=True,
        ) as mock_release,
    ):
        count = await _reconcile()

    assert count == 1
    assert doc.status == doc_status
    assert doc.error_code is None
    assert doc.error_message is None
    assert doc.finished_at is None
    repo.mark_failed.assert_awaited_once_with(
        task_id="t1",
        error_code=TaskErrorCode.TASK_STUCK.value,
        error_message="Задача зависла в processing (timeout)",
        stage="embed",
    )
    assert mock_release.await_count == 1


@pytest.mark.parametrize(
    ("doc_status", "stage"),
    [
        (DocumentStatus.EMBEDDING.value, "chunk"),
        (DocumentStatus.INDEXING.value, "embed"),
        (DocumentStatus.CHUNKING.value, "parse"),
        (DocumentStatus.PARSING.value, None),
        (DocumentStatus.INDEXING.value, "download"),
        (DocumentStatus.CHUNKING.value, "not-a-stage"),
    ],
)
async def test_stale_task_without_matching_stage_leaves_document(doc_status, stage):
    doc = _make_doc(doc_status)
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()), stage=stage)])

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 1
    assert doc.status == doc_status
    assert doc.error_code is None
    assert doc.error_message is None
    assert doc.finished_at is None
    repo.mark_failed.assert_awaited_once()


async def test_unknown_document_status_is_not_failed():
    """Колонка status — String(50) без CHECK: мусорное значение не роняет проход."""
    doc = _make_doc("wat")
    session = _make_session(doc)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()))])

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 1
    assert doc.status == "wat"
    repo.mark_failed.assert_awaited_once()


async def test_deleted_document_marks_task_failed_without_error():
    session = _make_session(doc=None)
    repo = _repo_with([_make_stale("t1", resource_id=str(uuid4()))])

    with _patch(session, repo):
        count = await _reconcile()

    assert count == 1
    repo.mark_failed.assert_awaited_once()
    session.commit.assert_awaited_once()
