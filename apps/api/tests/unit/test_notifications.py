"""Юнит-тесты контракта уведомлений.

Проверяют, что send_order_notification / send_escalation_notification при
исчерпании повторных попыток финализируют BackgroundTask (failed), а
OrderService.schedule_order_notification ставит задачу в очередь и записывает
 BackgroundTask на post-commit. Без Postgres/Redis — мокаются сессия, TaskTracker
и celery-таска.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from celery.exceptions import MaxRetriesExceededError

from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.services.orders import OrderService
from app.tasks.notifications import (
    _mark_notification_terminal_failure,
    send_order_notification,
)

CUSTOMER_ID = str(uuid4())


async def test_helper_marks_background_task_failed():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)

    with patch(
        "app.tasks.notifications.AsyncSessionLocal", return_value=session
    ), patch("app.tasks.notifications.TaskTracker") as tracker_cls:
        tracker = MagicMock()
        tracker.ensure_created = AsyncMock()
        tracker.fail = AsyncMock()
        tracker_cls.return_value = tracker

        await _mark_notification_terminal_failure(
            "tid", CUSTOMER_ID, "res", TaskType.ORDER_NOTIFICATION
        )

    tracker_cls.assert_called_once_with(
        session,
        "tid",
        TaskType.ORDER_NOTIFICATION,
        UUID(CUSTOMER_ID),
        resource_id="res",
    )
    tracker.ensure_created.assert_awaited_once()
    tracker.fail.assert_awaited_once_with(
        TaskErrorCode.NOTIFICATION_SEND_FAILED,
        "Превышено число попыток отправить уведомление",
        TaskStage.SENDING,
    )


def test_send_order_notification_happy_path_marks_completed():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)

    with patch(
        "app.tasks.notifications.AsyncSessionLocal", return_value=session
    ), patch("app.tasks.notifications.TaskTracker") as tracker_cls:
        tracker = MagicMock()
        tracker.ensure_created = AsyncMock()
        tracker.start = AsyncMock()
        tracker.complete = AsyncMock()
        tracker_cls.return_value = tracker

        result = send_order_notification("oid", CUSTOMER_ID)

    assert result == {"status": "completed", "order_id": "oid"}
    tracker.start.assert_awaited_once_with(TaskStage.SENDING)
    tracker.complete.assert_awaited_once_with(TaskStage.SENDING)


@patch(
    "app.tasks.notifications._mark_notification_terminal_failure",
    new_callable=AsyncMock,
)
def test_send_order_notification_marks_failed_on_retry_exhaustion(mock_mark):
    import asyncio

    real_run = asyncio.run
    state = {"n": 0}

    def fake_run(coro):
        state["n"] += 1
        if state["n"] == 1:
            coro.close()
            raise MaxRetriesExceededError("forced")
        return real_run(coro)

    with patch("app.tasks.notifications.asyncio.run", side_effect=fake_run):
        with pytest.raises(MaxRetriesExceededError):
            send_order_notification("oid", CUSTOMER_ID)

    mock_mark.assert_awaited_once_with(
        None, CUSTOMER_ID, "oid", TaskType.ORDER_NOTIFICATION
    )


@patch(
    "app.tasks.notifications._mark_notification_terminal_failure",
    new_callable=AsyncMock,
)
def test_send_escalation_notification_marks_failed_on_retry_exhaustion(mock_mark):
    import asyncio

    real_run = asyncio.run
    state = {"n": 0}

    def fake_run(coro):
        state["n"] += 1
        if state["n"] == 1:
            coro.close()
            raise MaxRetriesExceededError("forced")
        return real_run(coro)

    with patch("app.tasks.notifications.asyncio.run", side_effect=fake_run):
        with pytest.raises(MaxRetriesExceededError):
            from app.tasks.notifications import send_escalation_notification

            send_escalation_notification("esc-1", CUSTOMER_ID)

    mock_mark.assert_awaited_once_with(
        None, CUSTOMER_ID, "esc-1", TaskType.NOTIFICATION_SEND
    )


async def test_schedule_order_notification_enqueues_and_records():
    task_mock = MagicMock()
    task_mock.delay.return_value.id = "celery-task-id"

    with patch("app.services.orders.send_order_notification", task_mock), patch(
        "app.services.orders.record_task_enqueued", new_callable=AsyncMock
    ) as record:
        await OrderService(MagicMock(), UUID(CUSTOMER_ID)).schedule_order_notification(
            UUID(CUSTOMER_ID)
        )

    task_mock.delay.assert_called_once_with(
        order_id=CUSTOMER_ID, customer_id=CUSTOMER_ID
    )
    record.assert_awaited_once_with(
        "celery-task-id",
        TaskType.ORDER_NOTIFICATION,
        UUID(CUSTOMER_ID),
        resource_id=CUSTOMER_ID,
    )


async def test_schedule_order_notification_is_best_effort():
    task_mock = MagicMock()
    task_mock.delay.side_effect = RuntimeError("broker down")

    with patch("app.services.orders.send_order_notification", task_mock), patch(
        "app.services.orders.record_task_enqueued", new_callable=AsyncMock
    ) as record:
        # не должно пробросить исключение
        await OrderService(MagicMock(), UUID(CUSTOMER_ID)).schedule_order_notification(
            UUID(CUSTOMER_ID)
        )

    record.assert_not_awaited()
