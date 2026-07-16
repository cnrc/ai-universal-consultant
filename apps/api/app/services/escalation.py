"""Сервис для работы с эскалациями и уведомлениями."""

from typing import List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.orders import (
    EscalationEventRepository,
    NotificationTargetRepository,
    NotificationLogRepository,
)
from app.models.orders import EscalationEvent
from app.tasks.notifications import send_escalation_notification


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
        Создать событие эскалации и отправить уведомления менеджерам.
        """
        # Проверить, нет ли уже открытой эскалации для этого диалога
        existing = await self._escalation_repo.get_by_dialog(dialog_id)
        if existing and existing.status in ("open", "in_progress"):
            return existing

        # Создать эскалацию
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

        # Отправить уведомления
        await self._send_escalation_notifications(escalation)

        return escalation

    async def _send_escalation_notifications(
        self,
        escalation: EscalationEvent,
    ) -> None:
        """Отправить уведомления всем активным целям."""
        targets = await self._target_repo.list_active()

        for target in targets:
            # Создать лог уведомления
            log_data = {
                "customer_id": self._customer_id,
                "notification_target_id": target.id,
                "escalation_event_id": escalation.id,
                "notification_type": target.notification_type,
                "target_value": target.target_value,
                "subject": f"New escalation: Dialog {escalation.dialog_id}",
                "body": self._build_notification_body(escalation),
                "status": "pending",
            }
            log = await self._log_repo.create(log_data)
            await self._session.flush()

            # Отправить асинхронно через Celery
            send_escalation_notification.delay(
                log_id=str(log.id),
                customer_id=str(self._customer_id),
            )

    def _build_notification_body(self, escalation: EscalationEvent) -> str:
        """Сформировать тело уведомления."""
        return f"""
New escalation event requires attention:

Dialog ID: {escalation.dialog_id}
Lead ID: {escalation.lead_id}
Agent ID: {escalation.agent_id}
Reason: {escalation.reason}
Created: {escalation.created_at}

Please review and respond to the customer.
        """.strip()

    async def get_escalation(self, escalation_id: UUID) -> Optional[EscalationEvent]:
        """Получить эскалацию."""
        return await self._escalation_repo.get(escalation_id)

    async def list_escalations_by_status(
        self,
        status: str,
        skip: int = 0,
        limit: int = 100,
    ) -> List[EscalationEvent]:
        """Список эскалаций по статусу."""
        return await self._escalation_repo.list_by_status(status, skip, limit)

    async def count_escalations_by_status(self, status: str) -> int:
        """Подсчитать эскалации по статусу."""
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
