"""Тесты эндпоинтов GET /tasks (список) и GET /tasks/{task_id}.

Покрывают tenant-scoping (404 при чужой/несуществующей задаче) и корректный
маппинг BackgroundTask -> TaskStatusResponse, включая фильтры списка.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1.routers.tasks import get_task_status, list_tasks
from app.core.enums import ProcessingStatus, TaskStage, TaskType

CUSTOMER = uuid4()


def _make_task(
    *,
    task_id="t1",
    type_=TaskType.DOCUMENT_INDEXING.value,
    customer_id=CUSTOMER,
    status="completed",
    progress=100,
    stage="embed",
):
    t = MagicMock()
    t.id = task_id
    t.type = type_
    t.customer_id = customer_id
    t.resource_id = None
    t.stage = stage
    t.status = status
    t.progress = progress
    t.error_code = None
    t.error_message = None
    t.created_at = None
    t.started_at = None
    t.finished_at = None
    return t


@pytest.fixture
def repo():
    with patch("app.api.v1.routers.tasks.AsyncTaskRepository") as cls:
        instance = MagicMock()
        cls.return_value = instance
        instance.get = AsyncMock()
        instance.list_by_customer = AsyncMock()
        yield instance


class TestGetTaskStatus:
    async def test_returns_mapped_response(self, repo):
        repo.get.return_value = _make_task(task_id="t1")
        resp = await get_task_status("t1", customer_id=CUSTOMER, db=MagicMock())

        assert resp.task_id == "t1"
        assert resp.status == ProcessingStatus.COMPLETED
        assert resp.progress == 100
        assert resp.stage == TaskStage.EMBED
        assert resp.type == TaskType.DOCUMENT_INDEXING

    async def test_tenant_mismatch_returns_404(self, repo):
        repo.get.return_value = _make_task(customer_id=uuid4())
        with pytest.raises(HTTPException) as exc:
            await get_task_status("t1", customer_id=CUSTOMER, db=MagicMock())
        assert exc.value.status_code == 404

    async def test_missing_task_returns_404(self, repo):
        repo.get.return_value = None
        with pytest.raises(HTTPException) as exc:
            await get_task_status("t1", customer_id=CUSTOMER, db=MagicMock())
        assert exc.value.status_code == 404


class TestListTasks:
    async def test_returns_list_and_passes_filters(self, repo):
        repo.list_by_customer.return_value = [
            _make_task(task_id="t1"),
            _make_task(task_id="t2", status="failed", progress=10, stage="parse"),
        ]
        resp = await list_tasks(
            customer_id=CUSTOMER,
            db=MagicMock(),
            type=TaskType.DOCUMENT_INDEXING,
            status="completed",
            limit=10,
        )

        assert len(resp) == 2
        assert resp[0].task_id == "t1"
        assert resp[1].status == ProcessingStatus.FAILED
        assert resp[1].stage == TaskStage.PARSE
        repo.list_by_customer.assert_called_once_with(
            CUSTOMER, type=TaskType.DOCUMENT_INDEXING, status="completed", limit=10
        )

    async def test_empty_result(self, repo):
        repo.list_by_customer.return_value = []
        resp = await list_tasks(customer_id=CUSTOMER, db=MagicMock())
        assert resp == []
