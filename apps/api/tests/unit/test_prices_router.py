"""Тесты GET /prices/import/{task_id}.

Гарантируют:
- во frontend никогда не уходит сырой Celery-state, а только ProcessingStatus;
- для задач с записью background_task источник правды — БД (status/progress/stage/error_code),
  а celery-result используется только для поля result;
- tenant-scoping (404 при чужой задаче);
- legacy-задачи без строки БД отдаются по старой celery-только логике.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1.routers.prices import get_import_status
from app.core.enums import PROCESSING_STATUS_VALUES, ProcessingStatus, TaskStage

CUSTOMER = uuid4()


def _make_fake_result(state, *, ready=False, failed=False, result=None, info=None):
    fake = MagicMock()
    fake.status = state
    fake.ready.return_value = ready
    fake.failed.return_value = failed
    fake.result = result
    fake.info = info
    return fake


def _make_task(
    *,
    task_id="task-db",
    customer_id=CUSTOMER,
    status="completed",
    progress=80,
    stage="import_rows",
    error_code=None,
    error_message=None,
):
    t = MagicMock()
    t.id = task_id
    t.type = "price_import"
    t.customer_id = customer_id
    t.resource_id = None
    t.stage = stage
    t.status = status
    t.progress = progress
    t.error_code = error_code
    t.error_message = error_message
    t.created_at = None
    t.started_at = None
    t.finished_at = None
    return t


@pytest.fixture
def repo():
    with patch("app.api.v1.routers.prices.AsyncTaskRepository") as cls:
        instance = MagicMock()
        cls.return_value = instance
        instance.get = AsyncMock()
        yield instance


class TestGetImportStatusLegacyCeleryOnly:
    async def test_success_maps_to_completed(self, repo):
        repo.get.return_value = None
        fake = _make_fake_result("SUCCESS", ready=True, result={"total": 1})
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-1")
        assert resp.status == ProcessingStatus.COMPLETED
        assert resp.result == {"total": 1}
        assert resp.progress == 0
        assert resp.error is None

    async def test_failure_maps_to_failed_with_error(self, repo):
        repo.get.return_value = None
        fake = _make_fake_result(
            "FAILURE", ready=True, failed=True, info=RuntimeError("boom")
        )
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-2")
        assert resp.status == ProcessingStatus.FAILED
        assert resp.error == "boom"

    async def test_pending_maps_to_pending_without_result(self, repo):
        repo.get.return_value = None
        fake = _make_fake_result("PENDING", ready=False, failed=False)
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-3")
        assert resp.status == ProcessingStatus.PENDING
        assert resp.result is None
        assert resp.error is None

    async def test_started_maps_to_processing(self, repo):
        repo.get.return_value = None
        fake = _make_fake_result("STARTED", ready=False)
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-4")
        assert resp.status == ProcessingStatus.PROCESSING

    async def test_unknown_state_falls_back_to_pending(self, repo):
        repo.get.return_value = None
        fake = _make_fake_result("SOME_WEIRD_STATE", ready=False)
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-5")
        assert resp.status == ProcessingStatus.PENDING

    @pytest.mark.parametrize(
        "celery_state",
        [
            "PENDING",
            "RECEIVED",
            "STARTED",
            "PROGRESS",
            "RETRY",
            "SUCCESS",
            "FAILURE",
            "REVOKED",
            "UNEXPECTED_STATE",
        ],
    )
    async def test_never_returns_raw_celery_state(self, repo, celery_state):
        repo.get.return_value = None
        fake = _make_fake_result(celery_state, ready=True)
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status("task-x")
        assert resp.status in PROCESSING_STATUS_VALUES
        assert str(resp.status) != celery_state


class TestGetImportStatusFromDb:
    async def test_returns_progress_stage_error_code_from_row(self, repo):
        repo.get.return_value = _make_task(
            status="completed",
            progress=80,
            stage="import_rows",
            error_code="missing_field",
        )
        fake = _make_fake_result("SUCCESS", ready=True, result={"rows": 5})
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status(
                "task-db", customer_id=CUSTOMER, db=MagicMock()
            )
        assert resp.status == ProcessingStatus.COMPLETED
        assert resp.progress == 80
        assert resp.stage == TaskStage.IMPORT_ROWS
        assert resp.error_code == "missing_field"
        assert resp.result == {"rows": 5}
        assert resp.error is None

    async def test_failed_row_prefers_error_message(self, repo):
        repo.get.return_value = _make_task(status="failed", error_message="DB boom")
        fake = _make_fake_result(
            "FAILURE", ready=True, failed=True, info=RuntimeError("celery boom")
        )
        with patch("app.api.v1.routers.prices.AsyncResult", return_value=fake):
            resp = await get_import_status(
                "task-db", customer_id=CUSTOMER, db=MagicMock()
            )
        assert resp.status == ProcessingStatus.FAILED
        assert resp.error == "DB boom"

    async def test_tenant_mismatch_returns_404(self, repo):
        repo.get.return_value = _make_task(customer_id=uuid4())
        with pytest.raises(HTTPException) as exc:
            await get_import_status("task-db", customer_id=CUSTOMER, db=MagicMock())
        assert exc.value.status_code == 404
