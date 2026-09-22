"""Юнит-тесты tenant_slot — context manager для владения слотом.

Проверяет гарантии:
  1. Слот освобождается только владельцем (acquired flag).
  2. Недоступный слот НЕ блокирует воркер: ожидание идёт через
     task.retry(countdown=...) — доставка завершается, worker свободен.
  3. Ошибка до получения слота не вызывает освобождение.
  4. Ошибка после получения слота гарантированно освобождает слот.
  5. Исчерпание попыток ожидания / отсутствие task-инстанса →
     TenantSlotUnavailableError (а не голый MaxRetriesExceededError).
"""

from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from celery.exceptions import Retry

from app.tasks.tenant_limit import TenantSlotUnavailableError, tenant_slot

CUSTOMER_ID = "cust-test"


def _mock_task(retries: int = 0):
    task = MagicMock()
    task.request.retries = retries
    task.retry.side_effect = Retry("no slot")
    return task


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

    mock_acquire.assert_awaited_once_with(CUSTOMER_ID, owner_id=ANY, token=ANY)
    mock_release.assert_awaited_once_with(CUSTOMER_ID, owner_id=ANY, token=ANY)
    # release использует тот же lease, что и acquire (owner + token)
    acquire_call = mock_acquire.await_args
    release_call = mock_release.await_args
    assert acquire_call is not None and release_call is not None
    assert release_call.kwargs["owner_id"] == acquire_call.kwargs["owner_id"]
    assert release_call.kwargs["token"] == acquire_call.kwargs["token"]


async def test_owner_id_is_celery_task_request_id():
    """owner-ключ привязывается к Celery id — cancel/reconcile могут снять
    capacity именно этой задачи (а не блантно по тенанту)."""
    mock_task = _mock_task()
    mock_task.request.id = "celery-task-9"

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
        async with tenant_slot(CUSTOMER_ID, task=mock_task):
            pass

    acquire_call = mock_acquire.await_args
    release_call = mock_release.await_args
    assert acquire_call is not None and release_call is not None
    assert acquire_call.kwargs["owner_id"] == "celery-task-9"
    assert release_call.kwargs["owner_id"] == "celery-task-9"


async def test_slot_unavailable_schedules_celery_retry_without_release():
    """Нет слота → task.retry(countdown=15) освобождает worker, release не зовётся."""
    mock_task = _mock_task()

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
            async with tenant_slot(CUSTOMER_ID, task=mock_task):
                pass

    mock_task.retry.assert_called_once_with(countdown=15, max_retries=40)
    mock_release.assert_not_awaited()


async def test_retry_exhaustion_raises_tenant_slot_unavailable_without_release():
    """Попытки ожидания исчерпаны → TenantSlotUnavailableError, retry не вызывается."""
    mock_task = _mock_task(retries=40)
    mock_task.retry.side_effect = None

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
        with pytest.raises(TenantSlotUnavailableError):
            async with tenant_slot(CUSTOMER_ID, task=mock_task, max_retries=40):
                pass

    mock_task.retry.assert_not_called()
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

    mock_release.assert_awaited_once_with(CUSTOMER_ID, owner_id=ANY, token=ANY)


async def test_without_task_instance_raises_tenant_slot_unavailable():
    """Без task-инстанса ожидать слот некуда → fail-closed доменная ошибка."""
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
        with pytest.raises(TenantSlotUnavailableError):
            async with tenant_slot(CUSTOMER_ID):
                pass

    mock_release.assert_not_awaited()


async def test_custom_retry_params_passed_to_task_retry():
    mock_task = _mock_task()

    with (
        patch(
            "app.tasks.tenant_limit.acquire_tenant_slot",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch("app.tasks.tenant_limit.release_tenant_slot", new_callable=AsyncMock),
    ):
        with pytest.raises(Retry):
            async with tenant_slot(
                CUSTOMER_ID, task=mock_task, max_retries=10, countdown=30
            ):
                pass

    mock_task.retry.assert_called_once_with(countdown=30, max_retries=10)
