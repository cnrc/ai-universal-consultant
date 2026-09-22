"""Юнит-тесты финализации import_pricelist при окончательном отказе слота.

Покрывают, что при исчерпании повторных попыток получить tenant-слот
BackgroundTask переводится в failed (код tenant_slot_unavailable) вместо
зависания в pending. Без Postgres/Redis — мокаются AsyncSessionLocal,
TaskTracker и tenant_slot.
"""

from contextlib import asynccontextmanager
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from celery.exceptions import MaxRetriesExceededError

from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.tasks.prices import _mark_price_import_terminal_failure, import_pricelist

CUSTOMER_ID = str(uuid4())
FILE_URL = "https://example.com/prices.csv"


async def test_helper_marks_background_task_failed():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)

    with patch("app.tasks.prices.AsyncSessionLocal", return_value=session), patch(
        "app.tasks.prices.TaskTracker"
    ) as tracker_cls:
        tracker = MagicMock()
        tracker.ensure_created = AsyncMock()
        tracker.fail = AsyncMock()
        tracker_cls.return_value = tracker

        await _mark_price_import_terminal_failure("tid", CUSTOMER_ID, FILE_URL)

    tracker_cls.assert_called_once_with(
        session=session,
        task_id="tid",
        type=TaskType.PRICE_IMPORT,
        customer_id=UUID(CUSTOMER_ID),
        resource_id=FILE_URL,
    )
    tracker.ensure_created.assert_awaited_once()
    tracker.fail.assert_awaited_once_with(
        code=TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
        message="Превышено число попыток получить слот организации; импорт отменён",
        stage=TaskStage.DOWNLOAD,
    )
    session.commit.assert_awaited_once()


@patch("app.tasks.prices._mark_price_import_terminal_failure", new_callable=AsyncMock)
@patch("app.tasks.prices.tenant_slot")
def test_task_marks_failed_on_slot_retry_exhaustion(mock_tenant_slot, mock_mark):
    """tenant_slot context manager вызывает task.retry() при недоступности слота;
    если retries исчерпаны — Celery бросает MaxRetriesExceededError,
    который ловит import_pricelist и финализирует задачу как failed."""

    @asynccontextmanager
    async def _slot_unavailable(customer_id, task, **kwargs):
        raise MaxRetriesExceededError("forced")
        yield  # type: ignore[unreachable]

    mock_tenant_slot.side_effect = _slot_unavailable

    with pytest.raises(MaxRetriesExceededError):
        import_pricelist(CUSTOMER_ID, FILE_URL)

    mock_tenant_slot.assert_called_once_with(customer_id=CUSTOMER_ID, task=ANY)
    mock_mark.assert_awaited_once_with(
        task_id=None, customer_id=CUSTOMER_ID, resource_id=FILE_URL
    )
