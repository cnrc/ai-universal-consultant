"""Тесты эндпоинта GET /prices/import/{task_id}.

Гарантируют, что во frontend никогда не уходит сырой Celery-state
(PENDING/SUCCESS/FAILURE/...), а только каноничный ProcessingStatus.
"""

from unittest.mock import MagicMock, patch

import pytest

from app.api.v1.routers.prices import get_import_status
from app.core.enums import PROCESSING_STATUS_VALUES, ProcessingStatus


def _make_fake_result(state, *, ready=False, failed=False, result=None, info=None):
    fake = MagicMock()
    fake.status = state
    fake.ready.return_value = ready
    fake.failed.return_value = failed
    fake.result = result
    fake.info = info
    return fake


class TestGetImportStatus:
    async def test_success_maps_to_completed(self):
        fake = _make_fake_result(
            "SUCCESS", ready=True, result={"status": "completed", "total": 1}
        )
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ) as mock_ar:
            resp = await get_import_status("task-1")

        mock_ar.assert_called_once_with("task-1")
        assert resp.status == ProcessingStatus.COMPLETED
        assert resp.result == {"status": "completed", "total": 1}
        assert resp.error is None

    async def test_failure_maps_to_failed_with_error(self):
        fake = _make_fake_result(
            "FAILURE", ready=True, failed=True, info=RuntimeError("boom")
        )
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ):
            resp = await get_import_status("task-2")

        assert resp.status == ProcessingStatus.FAILED
        assert resp.error == "boom"

    async def test_pending_maps_to_pending_without_result(self):
        fake = _make_fake_result("PENDING", ready=False, failed=False)
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ):
            resp = await get_import_status("task-3")

        assert resp.status == ProcessingStatus.PENDING
        assert resp.result is None
        assert resp.error is None

    async def test_started_maps_to_processing(self):
        fake = _make_fake_result("STARTED", ready=False)
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ):
            resp = await get_import_status("task-4")

        assert resp.status == ProcessingStatus.PROCESSING

    async def test_unknown_state_falls_back_to_pending(self):
        fake = _make_fake_result("SOME_WEIRD_STATE", ready=False)
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ):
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
    async def test_never_returns_raw_celery_state(self, celery_state):
        fake = _make_fake_result(celery_state, ready=True)
        with patch(
            "app.api.v1.routers.prices.AsyncResult", return_value=fake
        ):
            resp = await get_import_status("task-x")

        # Всегда каноничный ProcessingStatus, никогда — сырой Celery-state.
        assert resp.status in PROCESSING_STATUS_VALUES
        assert str(resp.status) != celery_state
