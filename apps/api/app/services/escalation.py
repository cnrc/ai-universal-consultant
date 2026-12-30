"""Сервис для работы с эскалациями и уведомлениями."""

import logging
from typing import List, Optional
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskType
from app.repositories.orders import (
    EscalationEventRepository,
    NotificationTargetRepository,
    NotificationLogRepository,
)
from app.models.orders import EscalationEvent
from app.tasks.notifications import send_escalation_notification
from app.tasks.tracker import record_task_enqueued

logger = logging.getLogger(__name__)


class EscalationService:
    """Сервис эскалации диалогов на менеджера."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._session = session
        self._customer_id = customer_id
        self._escalation_repo = EscalationEventRepository(session, customer_id)
        self._target_repo = NotificationTargetRepository(session, customer_id)
        self._log_repo = NotificationLogRepository(session, customer_id)

    async def create_escalation(
        self,
        dialog_id: UUID,
        lead_id: UUID,
        agent_id: UUID,
        reason: Optional[str] = None,
    ) -> EscalationEvent:
        """
        Создать событие эскалации.
        """
        existing = await self._escalation_repo.get_by_dialog(dialog_id)
        if existing and existing.status in ("open", "in_progress"):
            return existing

        escalation_data = {
            "customer_id": self._customer_id,
            "dialog_id": dialog_id,
            "lead_id": lead_id,
            "agent_id": agent_id,
            "reason": reason or "Client requested manager assistance",
            "status": "open",
        }
        escalation = await self._escalation_repo.create(escalation_data)
        await self._session.flush()

        await self._create_notification_logs(escalation)
        return escalation

    async def _create_notification_logs(
        self, escalation: EscalationEvent
    ) -> List[UUID]:
        """Создать записи notification_log для всех активных целей уведомлений."""
        targets = await self._target_repo.list_active()
        log_ids = []

        for target in targets:
            log_data = {
                "customer_id": self._customer_id,
                "notification_target_id": target.id,
                "escalation_event_id": escalation.id,
                "notification_type": target.notification_type,
                "target_value": target.target_value,
                "subject": f"Новая эскалация: Диалог {escalation.dialog_id}",
                "body": self._build_notification_body(escalation),
                "status": "pending",
            }
            log = await self._log_repo.create(log_data)
            log_ids.append(log.id)

        if log_ids:
            await self._session.flush()

        return log_ids

    async def schedule_notifications(self, escalation_id: UUID) -> None:
        """Запланировать отправку уведомлений после commit.

        Best-effort: сбой постановки задачи в очередь (например, Redis/Celery
        недоступен) не должен приводить к падению вызывающего кода — иначе
        клиент вообще не получит ответ от агента (см. TelegramService.handle_webhook,
        где это исключение раньше пробрасывалось наружу и обрывало отправку
        сообщения в Telegram).
        """
        try:
            result = send_escalation_notification.delay(
                escalation_id=str(escalation_id),
                customer_id=str(self._customer_id),
            )
            await record_task_enqueued(
                result.id,
                TaskType.NOTIFICATION_SEND,
                self._customer_id,
                resource_id=str(escalation_id),
            )
        except Exception:
            logger.exception(
                "Не удалось поставить задачу уведомления об эскалации %s в очередь "
                "(Celery/Redis недоступны?). Эскалация создана в БД, но менеджер "
                "не будет уведомлен автоматически.",
                escalation_id,
            )

    def _build_notification_body(self, escalation: EscalationEvent) -> str:
        """Сформировать тело уведомления."""
        return f"""
*Новая эскалация требует внимания!*

*Диалог:* {escalation.dialog_id}
*Клиент:* {escalation.lead_id}
*Причина:* {escalation.reason}

*Ответьте в этом чате — сообщение уйдет клиенту.*
        """.strip()

    async def get_escalation(self, escalation_id: UUID) -> Optional[EscalationEvent]:
        """Получить эскалацию по ID."""
        return await self._escalation_repo.get(escalation_id)

    async def get_active_escalation_by_dialog(
        self, dialog_id: UUID
    ) -> Optional[EscalationEvent]:
        """Получить активную эскалацию по диалогу."""
        return await self._escalation_repo.get_by_dialog(dialog_id)

    async def list_escalations(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
        agent_id: Optional[UUID] = None,
        for_update: bool = False,
    ) -> List[EscalationEvent]:
        """Список эскалаций (с опциональным фильтром по агенту)."""
        if status:
            return await self._escalation_repo.list_by_status(
                status, skip, limit, agent_id=agent_id, for_update=for_update
            )
        escalations = await self._escalation_repo.list_all(skip, limit)
        if agent_id is not None:
            escalations = [e for e in escalations if e.agent_id == agent_id]
        return escalations

    async def count_escalations(self, status: Optional[str] = None) -> int:
        """Подсчитать эскалации."""
        return await self._escalation_repo.count_by_status(status)

    async def resolve_escalation(
        self,
        escalation_id: UUID,
        user_id: UUID,
        notes: Optional[str] = None,
    ) -> Optional[EscalationEvent]:
        """Закрыть эскалацию."""
        escalation = await self._escalation_repo.resolve_escalation(
            escalation_id, user_id, notes
        )
        if escalation:
            await self._session.flush()
        return escalation

    async def update_escalation_status(
        self,
        escalation_id: UUID,
        status: str,
    ) -> Optional[EscalationEvent]:
        """Обновить статус эскалации."""
        escalation = await self._escalation_repo.get(escalation_id)
        if not escalation:
            return None

        escalation.status = status
        await self._session.flush()
        return escalation

    async def commit(self) -> None:
        """Зафиксировать транзакцию."""
        await self._session.commit()
