"""
Celery-задачи для отправки уведомлений менеджерам.
"""

import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.models.orders import NotificationLog
from app.tasks.celery_app import app as celery_app
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)

engine = create_async_engine(settings.DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


@celery_app.task(name="send_escalation_notification", bind=True, max_retries=3)
def send_escalation_notification(self, escalation_id: str, customer_id: str) -> dict:
    """
    Отправить уведомления менеджерам об эскалации.
    Находит все pending notification_log для эскалации, логирует отправку
    и обновляет статус на sent/failed.
    """

    async def _process() -> dict:
        async with AsyncSessionLocal() as session:
            tracker = TaskTracker(
                session,
                self.request.id,
                TaskType.NOTIFICATION_SEND,
                UUID(customer_id),
                resource_id=str(escalation_id),
            )
            await tracker.ensure_created()

            stmt = select(NotificationLog).where(
                NotificationLog.escalation_event_id == UUID(escalation_id),
                NotificationLog.status == "pending",
            )
            result = await session.execute(stmt)
            logs = list(result.scalars().all())

            if not logs:
                logger.info(f"No pending notifications for escalation {escalation_id}")
                await tracker.complete(TaskStage.SENDING)

                await session.commit()
                return {
                    "status": "skipped",
                    "escalation_id": escalation_id,
                    "sent": 0,
                }

            await tracker.start(TaskStage.SENDING)
            sent = 0
            for log in logs:
                try:
                    # TODO: реализовать реальную отправку email/telegram/webhook
                    logger.info(
                        f"Sending {log.notification_type} notification "
                        f"to {log.target_value}: {log.subject}"
                    )

                    log.status = "completed"
                    sent += 1
                except Exception:
                    logger.exception(f"Failed to send notification {log.id}")
                    log.status = "failed"
                await tracker.progress(round(sent / len(logs) * 100), TaskStage.SENDING)

            await tracker.complete(TaskStage.SENDING)
            await session.commit()

            return {
                "status": "completed",
                "escalation_id": escalation_id,
                "sent": sent,
            }

    try:
        return asyncio.run(_process())
    except self.MaxRetriesExceededError:
        try:
            asyncio.run(
                _mark_notification_terminal_failure(
                    self.request.id,
                    customer_id,
                    str(escalation_id),
                    TaskType.NOTIFICATION_SEND,
                )
            )
        except Exception:
            logger.exception(
                "Не удалось пометить send_escalation_notification как failed"
            )
        raise
    except Exception as exc:
        logger.exception(f"Error processing escalation {escalation_id}")
        raise self.retry(exc=exc, countdown=60 * (2**self.request.retries))


async def _mark_notification_terminal_failure(
    task_id: str, customer_id: str, resource_id: str, task_type: TaskType
) -> None:
    async with AsyncSessionLocal() as session:
        tracker = TaskTracker(
            session,
            task_id,
            task_type,
            UUID(customer_id),
            resource_id=resource_id,
        )
        await tracker.ensure_created()
        await tracker.fail(
            TaskErrorCode.NOTIFICATION_SEND_FAILED,
            "Превышено число попыток отправить уведомление",
            TaskStage.SENDING,
        )
        await session.commit()


@celery_app.task(name="send_order_notification", bind=True, max_retries=3)
def send_order_notification(self, order_id: str, customer_id: str) -> dict:
    """
    Отправить уведомление о новом заказе.
    """

    async def _process() -> dict:
        async with AsyncSessionLocal() as session:
            tracker = TaskTracker(
                session,
                self.request.id,
                TaskType.ORDER_NOTIFICATION,
                UUID(customer_id),
                resource_id=order_id,
            )
            await tracker.ensure_created()
            await tracker.start(TaskStage.SENDING)
            # TODO: реальная отправка email/telegram/webhook
            logger.info(f"Sending order notification for order {order_id}")
            await tracker.complete(TaskStage.SENDING)
            await session.commit()
            return {"status": "completed", "order_id": order_id}

    try:
        return asyncio.run(_process())
    except self.MaxRetriesExceededError:
        try:
            asyncio.run(
                _mark_notification_terminal_failure(
                    self.request.id, customer_id, order_id, TaskType.ORDER_NOTIFICATION
                )
            )
        except Exception:
            logger.exception("Не удалось пометить send_order_notification как failed")
        raise
    except Exception as exc:
        logger.exception(f"Error sending order notification {order_id}")
        raise self.retry(exc=exc, countdown=60 * (2**self.request.retries))
