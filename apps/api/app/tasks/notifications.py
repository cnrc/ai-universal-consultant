"""
Celery-задачи для отправки уведомлений менеджерам.
"""

import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select

from app.core.enums import TaskErrorCode, TaskStage, TaskType
from app.db.session import SessionLocal
from app.integrations.telegram.client import TelegramClient
from app.models.orders import EscalationEvent, NotificationLog
from app.repositories.telegram import get_bot_config_by_agent_global
from app.services.telegram_connection import safe_decrypt_token
from app.tasks.celery_app import app as celery_app
from app.tasks.tracker import TaskTracker

logger = logging.getLogger(__name__)


@celery_app.task(name="send_escalation_notification", bind=True, max_retries=3)
def send_escalation_notification(self, escalation_id: str, customer_id: str) -> dict:
    """
    Отправить уведомления менеджерам об эскалации.
    Находит все pending notification_log для эскалации, логирует отправку
    и обновляет статус на sent/failed.
    """

    async def _process() -> dict:
        async with SessionLocal() as session:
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
                    if log.notification_type == "telegram":
                        ok, error_text = await _send_telegram_notification(session, log)
                        if not ok:
                            log.status = "failed"
                            log.error_message = error_text
                            await tracker.progress(
                                round(sent / len(logs) * 100), TaskStage.SENDING
                            )
                            continue
                        log.status = "completed"
                        log.sent_at = datetime.now(timezone.utc)
                        log.error_message = None
                        sent += 1
                    else:
                        # TODO: реализовать реальную отправку email/webhook
                        logger.info(
                            f"Sending {log.notification_type} notification "
                            f"to {log.target_value}: {log.subject}"
                        )
                        log.status = "completed"
                        log.sent_at = datetime.now(timezone.utc)
                        sent += 1
                except Exception as exc:  # noqa: BLE001
                    logger.exception(f"Failed to send notification {log.id}")
                    log.status = "failed"
                    log.error_message = type(exc).__name__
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


async def _send_telegram_notification(
    session, log: NotificationLog
) -> tuple[bool, str | None]:
    """Отправить уведомление менеджеру в Telegram с inline-кнопкой выбора
    эскалации. Возвращает (успех, безопасный текст ошибки)."""
    if log.escalation_event_id is None:
        return False, "notification_without_escalation"
    escalation = await session.get(EscalationEvent, log.escalation_event_id)
    if escalation is None or escalation.customer_id != log.customer_id:
        return False, "escalation_not_found"
    config = await get_bot_config_by_agent_global(session, escalation.agent_id)
    if (
        config is None
        or config.customer_id != log.customer_id
        or config.webhook_status == "legacy_unverified"
    ):
        return False, "telegram_bot_not_configured"
    token = safe_decrypt_token(config.bot_token_encrypted)
    if token is None:
        return False, "token_unreadable"
    try:
        chat_id = int(str(log.target_value))
    except (TypeError, ValueError):
        return False, "invalid_telegram_target"
    reply_markup = {
        "inline_keyboard": [
            [
                {
                    "text": "Ответить клиенту",
                    "callback_data": f"esc:{escalation.id}",
                }
            ]
        ]
    }
    client = TelegramClient(token)
    try:
        sent = await client.send_message(
            chat_id=chat_id, text=log.body, reply_markup=reply_markup
        )
    except Exception as exc:  # noqa: BLE001 - не раскрываем секреты
        logger.error(
            "telegram_escalation_notification_error notification_id=%s error_type=%s",
            log.id,
            type(exc).__name__,
        )
        sent = False
    finally:
        await client.close()
    if not sent:
        return False, "telegram_send_failed"
    return True, None


async def _mark_notification_terminal_failure(
    task_id: str, customer_id: str, resource_id: str, task_type: TaskType
) -> None:
    async with SessionLocal() as session:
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
        async with SessionLocal() as session:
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
