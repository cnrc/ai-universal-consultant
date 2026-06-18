from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository, ModelT


class BaseTenantRepository(BaseRepository[ModelT]):
    def __init__(
        self,
        session: AsyncSession,
        current_customer_id: UUID,
        model_class: type[ModelT],
    ) -> None:
        super().__init__(session, model_class)
        self.current_customer_id = current_customer_id

    def _apply_tenant_filter(self, stmt):
        return stmt.where(
            self._model.customer_id == self.current_customer_id  # type: ignore[attr-defined]
        )

    async def get(self, id: UUID) -> ModelT | None:
        stmt = self._apply_tenant_filter(
            select(self._model).where(self._model.id == id)  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def list(self, **filters: Any) -> list[ModelT]:
        stmt = self._apply_tenant_filter(select(self._model))
        if filters:
            stmt = stmt.where(
                *[getattr(self._model, k) == v for k, v in filters.items()]
            )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, data: dict[str, Any]) -> ModelT:
        data["customer_id"] = self.current_customer_id
        return await super().create(data)

    async def update(self, id: UUID, data: dict[str, Any]) -> ModelT | None:
        if "customer_id" in data:
            raise ValueError("customer_id cannot be updated")
        stmt = self._apply_tenant_filter(
            select(self._model).where(self._model.id == id)  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        instance = result.scalar_one_or_none()
        if instance is None:
            return None
        for key, value in data.items():
            setattr(instance, key, value)
        await self._session.flush()
        await self._session.refresh(instance)
        return instance  # type: ignore[no-any-return]

    async def delete(self, id: UUID) -> bool:
        stmt = self._apply_tenant_filter(
            select(self._model).where(self._model.id == id)  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        instance = result.scalar_one_or_none()
        if instance is None:
            return False
        await self._session.delete(instance)
        return True
