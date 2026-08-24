"""Юнит-тесты финализации import_pricelist при окончательном отказе слота.

Покрывают, что при исчерпании повторных попыток получить tenant-слот
BackgroundTask переводится в failed (код tenant_slot_unavailable) вместо
зависания в pending. Без Postgres/Redis — мокаются AsyncSessionLocal,
TaskTracker и tenant_limit.
"""

from unittest.mock import AsyncMock, MagicMock, patch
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
        session, "tid", TaskType.PRICE_IMPORT, UUID(CUSTOMER_ID), resource_id=FILE_URL
    )
    tracker.ensure_created.assert_awaited_once()
    tracker.fail.assert_awaited_once_with(
        TaskErrorCode.TENANT_SLOT_UNAVAILABLE,
        "Превышено число попыток получить слот организации; импорт отменён",
        TaskStage.DOWNLOAD,
    )
    session.commit.assert_awaited_once()


@patch("app.tasks.prices._mark_price_import_terminal_failure", new_callable=AsyncMock)
@patch("app.tasks.prices.release_tenant_slot", new_callable=AsyncMock)
@patch("app.tasks.prices.acquire_tenant_slot")
def test_task_marks_failed_on_slot_retry_exhaustion(
    mock_acquire, mock_release, mock_mark
):
    # имитируем окончательный отказ слота (MaxRetriesExceededError)
    mock_acquire.side_effect = MaxRetriesExceededError("forced")

    with pytest.raises(MaxRetriesExceededError):
        import_pricelist(CUSTOMER_ID, FILE_URL)

    # запись BackgroundTask помечена failed с понятными аргументами
    # (первый аргумент — task_id из self.request.id, при прямом вызове None)
    mock_mark.assert_awaited_once_with(None, CUSTOMER_ID, FILE_URL)
    # слот всё равно освобождаем в finally
    mock_release.assert_awaited_once_with(CUSTOMER_ID)
