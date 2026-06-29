from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.agent import AgentRepository
from app.repositories.prompt_template import PromptTemplateRepository
from app.repositories.llm_provider_config import LlmProviderConfigRepository
from app.schemas.agent import AgentCreate, AgentUpdate
from app.models.phase2 import Agent


class AgentService:
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = AgentRepository(session, customer_id)
        self._prompt_repo = PromptTemplateRepository(session, customer_id)
        self._provider_repo = LlmProviderConfigRepository(session, customer_id)
        self._session = session
        self._customer_id = customer_id

    async def _validate_references(
        self,
        prompt_template_id: Optional[UUID],
        provider_config_id: Optional[UUID],
    ) -> None:
        if prompt_template_id is not None:
            pt = await self._prompt_repo.get(prompt_template_id)
            if pt is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Prompt template not found",
                )
        if provider_config_id is not None:
            pc = await self._provider_repo.get(provider_config_id)
            if pc is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="LLM provider config not found",
                )

    async def create(self, data: AgentCreate) -> Agent:
        await self._validate_references(
            data.prompt_template_id, data.provider_config_id
        )
        instance = await self._repo.create(data.model_dump())
        await self._session.commit()
        return instance

    async def get(self, id: UUID) -> Optional[Agent]:
        return await self._repo.get(id)

    async def list(self) -> list[Agent]:
        return await self._repo.list()

    async def update(self, id: UUID, data: AgentUpdate) -> Optional[Agent]:
        dump = data.model_dump(exclude_unset=True)
        if not dump:
            return await self._repo.get(id)
        await self._validate_references(
            data.prompt_template_id, data.provider_config_id
        )
        instance = await self._repo.update(id, dump)
        if instance:
            await self._session.commit()
        return instance

    async def delete(self, id: UUID) -> bool:
        result = await self._repo.delete(id)
        if result:
            await self._session.commit()
        return result
