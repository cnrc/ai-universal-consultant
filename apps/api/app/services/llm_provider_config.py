from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt_value
from app.integrations.llm import get_supported_provider_types
from app.repositories.llm_provider_config import LlmProviderConfigRepository
from app.schemas.llm_provider_config import (
    LlmProviderConfigCreate,
    LlmProviderConfigUpdate,
)
from app.models.phase2 import LlmProviderConfig


def _validate_provider_type(provider_type: str) -> None:
    """Проверяет, что provider_type есть в реестре поддерживаемых адаптеров.

    Бросает 422, а не 400, чтобы клиент получал структурированную ошибку
    в том же формате, что и ошибки Pydantic (detail — строка с описанием).
    """
    supported = get_supported_provider_types()
    if provider_type not in supported:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unsupported provider type '{provider_type}'. "
                f"Supported: {', '.join(sorted(supported))}."
            ),
        )


class LlmProviderConfigService:
    """CRUD для конфигураций LLM с шифрованием API-ключей текущим master key."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._repo = LlmProviderConfigRepository(session, customer_id)
        self._session = session

    async def create(self, data: LlmProviderConfigCreate) -> LlmProviderConfig:
        _validate_provider_type(data.provider_type)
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
        if data.provider_type is not None:
            _validate_provider_type(data.provider_type)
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
