from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt_value
from app.repositories.llm_provider_config import LlmProviderConfigRepository
from app.schemas.llm_provider_config import (
    LlmProviderConfigCreate,
    LlmProviderConfigUpdate,
)
from app.models.phase2 import LlmProviderConfig


class LlmProviderConfigService:
    """CRUD для конфигураций LLM с шифрованием API-ключей текущим master key."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = LlmProviderConfigRepository(session, customer_id)
        self._session = session

    async def create(self, data: LlmProviderConfigCreate) -> LlmProviderConfig:
        dump = data.model_dump(exclude={"api_key_plaintext"})
        dump["api_key_encrypted"] = encrypt_value(data.api_key_plaintext)
        instance = await self._repo.create(dump)
        await self._session.commit()
        return instance

    async def get(self, id: UUID) -> Optional[LlmProviderConfig]:
        return await self._repo.get(id)

    async def list(self) -> list[LlmProviderConfig]:
        return await self._repo.list()

    async def update(
        self, id: UUID, data: LlmProviderConfigUpdate
    ) -> Optional[LlmProviderConfig]:
        dump = data.model_dump(exclude={"api_key_plaintext"}, exclude_unset=True)
        if data.api_key_plaintext is not None:
            dump["api_key_encrypted"] = encrypt_value(data.api_key_plaintext)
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
