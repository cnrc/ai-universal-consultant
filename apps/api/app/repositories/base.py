from typing import Any, Generic, TypeVar
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    def __init__(self, session: AsyncSession, model_class: type[ModelT]) -> None:
        self._session = session
        self._model = model_class

    async def get(self, id: UUID) -> ModelT | None:
        stmt = select(self._model).where(
            self._model.id == id  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list(self, **filters: Any) -> list[ModelT]:
        stmt = select(self._model)
        if filters:
            stmt = stmt.where(
                *[getattr(self._model, k) == v for k, v in filters.items()]
            )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, data: dict[str, Any]) -> ModelT:
        instance = self._model(**data)
        self._session.add(instance)
        await self._session.commit()
        await self._session.refresh(instance)
        return instance

    async def update(self, id: UUID, data: dict[str, Any]) -> ModelT | None:
        stmt = select(self._model).where(
            self._model.id == id  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        instance = result.scalar_one_or_none()
        if instance is None:
            return None
        for key, value in data.items():
            setattr(instance, key, value)
        await self._session.commit()
        await self._session.refresh(instance)
        return instance

    async def delete(self, id: UUID) -> bool:
        stmt = select(self._model).where(
            self._model.id == id  # type: ignore[attr-defined]
        )
        result = await self._session.execute(stmt)
        instance = result.scalar_one_or_none()
        if instance is None:
            return False
        await self._session.delete(instance)
        await self._session.commit()
        return True
