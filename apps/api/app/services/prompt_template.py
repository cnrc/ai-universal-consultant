from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.prompt_template import PromptTemplateRepository
from app.schemas.prompt_template import (
    PromptTemplateCreate,
    PromptTemplateUpdate,
)
from app.models.phase2 import PromptTemplate


class PromptTemplateService:
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = PromptTemplateRepository(session, customer_id)
        self._session = session

    async def create(self, data: PromptTemplateCreate) -> PromptTemplate:
        instance = await self._repo.create(data.model_dump())
        await self._session.commit()
        return instance

    async def get(self, id: UUID) -> Optional[PromptTemplate]:
        return await self._repo.get(id)

    async def list(self) -> list[PromptTemplate]:
        return await self._repo.list()

    async def update(
        self, id: UUID, data: PromptTemplateUpdate
    ) -> Optional[PromptTemplate]:
        dump = data.model_dump(exclude_unset=True)
        if not dump:
            return await self._repo.get(id)
        instance = await self._repo.update(id, dump)
        if instance:
            await self._session.commit()
        return instance

    async def delete(self, id: UUID) -> bool:
        result = await self._repo.delete(id)
        if result:
            await self._session.commit()
        return result
