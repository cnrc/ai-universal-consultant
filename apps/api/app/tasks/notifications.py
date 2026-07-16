"""
Celery-задачи для отправки уведомлений менеджерам.
"""

import logging

from app.tasks.celery_app import app as celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="send_escalation_notification", bind=True, max_retries=3)
def send_escalation_notification(self, log_id: str, customer_id: str) -> dict:
    """
    Отправить уведомление менеджеру об эскалации.
    В данный момент только логирует, но можно добавить реальную отправку email/telegram.
    """
    try:
        logger.info(
            f"Processing escalation notification: log_id={log_id}, customer_id={customer_id}"
        )

        # TODO: Реализовать реальную отправку через email/telegram/webhook
        # Пример:
        # - Получить NotificationLog из БД
        # - Отправить через соответствующий сервис (SMTP, Telegram API, webhook)
        # - Обновить статус на 'sent' или 'failed'

        logger.info(f"Escalation notification {log_id} sent successfully")

        return {
            "status": "sent",
            "log_id": log_id,
            "customer_id": customer_id,
        }

    except Exception as exc:
        logger.error(f"Error sending notification {log_id}: {exc}")
        # Retry с экспоненциальной задержкой
        raise self.retry(exc=exc, countdown=60 * (2**self.request.retries))


@celery_app.task(name="send_order_notification")
def send_order_notification(order_id: str, customer_id: str) -> dict:
    """
    Отправить уведомление о новом заказе.
    """
    logger.info(f"Sending order notification for order {order_id}")
    # TODO: Реализовать отправку уведомлений о заказах
    return {"status": "pending", "order_id": order_id}
