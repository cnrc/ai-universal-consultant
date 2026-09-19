"""Юнит-тесты tenant_slot — context manager для владения слотом.

Проверяет все 4 гарантии из ТЗ:
  1. Слот освобождается только владельцем.
  2. Повторная попытка не освобождает чужой слот.
  3. Ошибка до получения слота не вызывает освобождение.
  4. Ошибка после получения слота гарантированно освобождает слот.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from celery.exceptions import MaxRetriesExceededError, Retry

from app.tasks.tenant_limit import tenant_slot

CUSTOMER_ID = "cust-test"


async def test_happy_path_acquires_and_releases():
    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=True,
        ) as mock_acquire,
        patch(
            "app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock
        ) as mock_release,
    ):
        async with tenant_slot(CUSTOMER_ID):
            pass

    mock_acquire.assert_awaited_once_with(CUSTOMER_ID)
    mock_release.assert_awaited_once_with(CUSTOMER_ID)


async def test_slot_unavailable_retries_without_release():
    mock_task = MagicMock()
    mock_task.retry.side_effect = Retry("no slot")

    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch(
            "app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock
        ) as mock_release,
    ):
        with pytest.raises(Retry):
            async with tenant_slot(CUSTOMER_ID, mock_task):
                pass

    mock_task.retry.assert_called_once_with(countdown=15, max_retries=40)
    mock_release.assert_not_awaited()


async def test_retry_exhaustion_no_release():
    """MaxRetriesExceededError — слот не был получен, release не вызывается."""
    mock_task = MagicMock()
    mock_task.retry.side_effect = MaxRetriesExceededError("exhausted")

    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch(
            "app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock
        ) as mock_release,
    ):
        with pytest.raises(MaxRetriesExceededError):
            async with tenant_slot(CUSTOMER_ID, mock_task):
                pass

    mock_release.assert_not_awaited()


async def test_work_exception_releases_slot():
    """Ошибка внутри тела → слот всё равно освобождается."""
    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock
        ) as mock_release,
    ):
        with pytest.raises(RuntimeError, match="boom"):
            async with tenant_slot(CUSTOMER_ID):
                raise RuntimeError("boom")

    mock_release.assert_awaited_once_with(CUSTOMER_ID)


async def test_no_task_instance_raises_runtime_error():
    """Без task-инстанса при недоступном слоте → RuntimeError."""
    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch(
            "app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock
        ) as mock_release,
    ):
        with pytest.raises(RuntimeError, match="no task instance"):
            async with tenant_slot(CUSTOMER_ID):
                pass

    mock_release.assert_not_awaited()


async def test_custom_retry_params():
    mock_task = MagicMock()
    mock_task.retry.side_effect = Retry("no slot")

    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch("app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock),
    ):
        with pytest.raises(Retry):
            async with tenant_slot(CUSTOMER_ID, max_retries=10, countdown=30):
                pass

    mock_task.retry.assert_called_once_with(countdown=30, max_retries=10)
