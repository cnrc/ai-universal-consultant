from typing import Any, Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.tenant import BaseTenantRepository
from app.models.chat import Lead, Dialog, DialogMessage


class LeadRepository(BaseTenantRepository[Lead]):
    def __init__(self, session: AsyncSession, current_customer_id: UUID) -> None:
        super().__init__(session, current_customer_id, Lead)

    async def get_by_external_id(
        self, external_id: str, platform: str
    ) -> Optional[Lead]:
        stmt = self._apply_tenant_filter(
            select(Lead).where(
                Lead.external_id == external_id,
                Lead.platform == platform,
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def list_by_platform(self, platform: str) -> list[Lead]:
        stmt = self._apply_tenant_filter(select(Lead).where(Lead.platform == platform))
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


class DialogRepository(BaseTenantRepository[Dialog]):
    def __init__(self, session: AsyncSession, current_customer_id: UUID) -> None:
        super().__init__(session, current_customer_id, Dialog)

    async def get_active_dialog(
        self, lead_id: UUID, agent_id: UUID
    ) -> Optional[Dialog]:
        stmt = self._apply_tenant_filter(
            select(Dialog).where(
                Dialog.lead_id == lead_id,
                Dialog.agent_id == agent_id,
                Dialog.status == "active",
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def list_by_status(self, status: str) -> list[Dialog]:
        stmt = self._apply_tenant_filter(select(Dialog).where(Dialog.status == status))
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def close_dialog(self, dialog_id: UUID) -> Optional[Dialog]:
        return await self.update(dialog_id, {"status": "closed"})

    async def escalate_dialog(self, dialog_id: UUID) -> Optional[Dialog]:
        return await self.update(dialog_id, {"status": "escalated"})

    async def list_paginated(
        self, skip: int = 0, limit: int = 100, **filters: Any
    ) -> list[Dialog]:
        stmt = self._apply_tenant_filter(select(Dialog))
        if filters:
            stmt = stmt.where(*[getattr(Dialog, k) == v for k, v in filters.items()])
        stmt = stmt.order_by(Dialog.updated_at.desc()).offset(skip).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def count(self, **filters: Any) -> int:
        stmt = (
            select(func.count())
            .select_from(Dialog)
            .where(Dialog.customer_id == self.current_customer_id)
        )
        if filters:
            stmt = stmt.where(*[getattr(Dialog, k) == v for k, v in filters.items()])
        result = await self._session.execute(stmt)
        return result.scalar_one()


class DialogMessageRepository(BaseTenantRepository[DialogMessage]):
    def __init__(self, session: AsyncSession, current_customer_id: UUID) -> None:
        super().__init__(session, current_customer_id, DialogMessage)

    async def list_by_dialog(self, dialog_id: UUID) -> list[DialogMessage]:
        stmt = self._apply_tenant_filter(
            select(DialogMessage)
            .where(DialogMessage.dialog_id == dialog_id)
            .order_by(DialogMessage.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
