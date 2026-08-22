"""
Celery-задачи для отправки уведомлений менеджерам.
"""

import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.enums import TaskStage, TaskType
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
    except Exception as exc:
        logger.exception(f"Error processing escalation {escalation_id}")
        raise self.retry(exc=exc, countdown=60 * (2**self.request.retries))


@celery_app.task(name="send_order_notification")
def send_order_notification(order_id: str, customer_id: str) -> dict:
    """
    Отправить уведомление о новом заказе.
    """
    logger.info(f"Sending order notification for order {order_id}")
    return {"status": "pending", "order_id": order_id}
