"""Репозитории для работы с заказами, эскалациями и уведомлениями."""

from typing import Optional, List
from uuid import UUID
from datetime import datetime, timezone

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from sqlalchemy import func

from app.repositories.tenant import BaseTenantRepository
from app.models.orders import (
    PreliminaryOrder,
    OrderItem,
    EscalationEvent,
    NotificationTarget,
    NotificationLog,
)


class PreliminaryOrderRepository(BaseTenantRepository[PreliminaryOrder]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, PreliminaryOrder)

    async def count(self, status: Optional[str] = None) -> int:
        stmt = (
            select(func.count())
            .select_from(PreliminaryOrder)
            .where(
                PreliminaryOrder.customer_id == self.current_customer_id,
            )
        )
        if status:
            stmt = stmt.where(PreliminaryOrder.status == status)
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def list_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> List[PreliminaryOrder]:
        stmt = (
            select(PreliminaryOrder)
            .options(selectinload(PreliminaryOrder.items))
            .where(PreliminaryOrder.customer_id == self.current_customer_id)
            .order_by(PreliminaryOrder.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_with_items(self, order_id: UUID) -> Optional[PreliminaryOrder]:
        stmt = (
            select(PreliminaryOrder)
            .options(selectinload(PreliminaryOrder.items))
            .where(
                and_(
                    PreliminaryOrder.id == order_id,
                    PreliminaryOrder.customer_id == self.current_customer_id,
                )
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_dialog(self, dialog_id: UUID) -> List[PreliminaryOrder]:
        stmt = (
            select(PreliminaryOrder)
            .where(
                and_(
                    PreliminaryOrder.dialog_id == dialog_id,
                    PreliminaryOrder.customer_id == self.current_customer_id,
                )
            )
            .order_by(PreliminaryOrder.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_status(
        self,
        status: str,
        skip: int = 0,
        limit: int = 100,
    ) -> List[PreliminaryOrder]:
        stmt = (
            select(PreliminaryOrder)
            .options(selectinload(PreliminaryOrder.items))
            .where(
                and_(
                    PreliminaryOrder.status == status,
                    PreliminaryOrder.customer_id == self.current_customer_id,
                )
            )
            .order_by(PreliminaryOrder.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def confirm_order(
        self,
        order_id: UUID,
        user_id: UUID,
    ) -> Optional[PreliminaryOrder]:
        order = await self.get(order_id)
        if order is None:
            return None

        order.status = "confirmed"
        order.confirmed_at = datetime.now(timezone.utc)
        order.confirmed_by_user_id = user_id
        order.updated_at = datetime.now(timezone.utc)

        await self._session.flush()
        return order


class OrderItemRepository(BaseTenantRepository[OrderItem]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, OrderItem)

    async def list_by_order(self, order_id: UUID) -> List[OrderItem]:
        """Получить все позиции заказа."""
        stmt = (
            select(OrderItem)
            .where(
                and_(
                    OrderItem.order_id == order_id,
                    OrderItem.customer_id == self.current_customer_id,
                )
            )
            .order_by(OrderItem.created_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


class EscalationEventRepository(BaseTenantRepository[EscalationEvent]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, EscalationEvent)

    async def count_by_status(self, status: Optional[str] = None) -> int:
        stmt = (
            select(func.count())
            .select_from(EscalationEvent)
            .where(
                EscalationEvent.customer_id == self.current_customer_id,
            )
        )
        if status:
            stmt = stmt.where(EscalationEvent.status == status)
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def list_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> List[EscalationEvent]:
        stmt = (
            select(EscalationEvent)
            .where(EscalationEvent.customer_id == self.current_customer_id)
            .order_by(EscalationEvent.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_dialog(self, dialog_id: UUID) -> Optional[EscalationEvent]:
        """Получить последнее событие эскалации для диалога."""
        stmt = (
            select(EscalationEvent)
            .where(
                and_(
                    EscalationEvent.dialog_id == dialog_id,
                    EscalationEvent.customer_id == self.current_customer_id,
                )
            )
            .order_by(EscalationEvent.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def list_by_status(
        self,
        status: str,
        skip: int = 0,
        limit: int = 100,
        agent_id: Optional[UUID] = None,
        for_update: bool = False,
    ) -> List[EscalationEvent]:
        """Получить эскалации по статусу с пагинацией."""
        conditions = [
            EscalationEvent.status == status,
            EscalationEvent.customer_id == self.current_customer_id,
        ]
        if agent_id is not None:
            conditions.append(EscalationEvent.agent_id == agent_id)
        stmt = (
            select(EscalationEvent)
            .where(and_(*conditions))
            .order_by(EscalationEvent.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def resolve_escalation(
        self,
        escalation_id: UUID,
        user_id: UUID,
        notes: Optional[str] = None,
    ) -> Optional[EscalationEvent]:
        """Закрыть эскалацию."""
        escalation = await self.get(escalation_id)
        if escalation is None:
            return None

        escalation.status = "resolved"
        escalation.resolved_at = datetime.now(timezone.utc)
        escalation.resolved_by_user_id = user_id
        escalation.resolution_notes = notes
        escalation.updated_at = datetime.now(timezone.utc)

        await self._session.flush()
        return escalation


class NotificationTargetRepository(BaseTenantRepository[NotificationTarget]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, NotificationTarget)

    async def list_active(
        self,
        notification_type: Optional[str] = None,
    ) -> List[NotificationTarget]:
        """Получить активные цели уведомлений."""
        conditions = [
            NotificationTarget.customer_id == self.current_customer_id,
            NotificationTarget.is_active == True,  # noqa: E712
        ]
        if notification_type:
            conditions.append(NotificationTarget.notification_type == notification_type)

        stmt = select(NotificationTarget).where(and_(*conditions))
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


class NotificationLogRepository(BaseTenantRepository[NotificationLog]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, NotificationLog)

    async def list_by_escalation(
        self,
        escalation_id: UUID,
    ) -> List[NotificationLog]:
        """Получить все уведомления для эскалации."""
        stmt = (
            select(NotificationLog)
            .where(
                and_(
                    NotificationLog.escalation_event_id == escalation_id,
                    NotificationLog.customer_id == self.current_customer_id,
                )
            )
            .order_by(NotificationLog.created_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def mark_sent(
        self,
        log_id: UUID,
    ) -> Optional[NotificationLog]:
        """Отметить уведомление как отправленное."""
        log = await self.get(log_id)
        if log is None:
            return None

        log.status = "completed"
        log.sent_at = datetime.now(timezone.utc)
        await self._session.flush()
        return log

    async def mark_failed(
        self,
        log_id: UUID,
        error_message: str,
    ) -> Optional[NotificationLog]:
        """Отметить уведомление как неудачное."""
        log = await self.get(log_id)
        if log is None:
            return None

        log.status = "failed"
        log.error_message = error_message
        await self._session.flush()
        return log
