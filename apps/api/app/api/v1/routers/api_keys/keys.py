from typing import Any
from uuid import UUID
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User, ApiKey
from app.services.api_key import ApiKeyService

router = APIRouter(tags=["Widget API Keys Management"])


class KeyCreate(BaseModel):
    """Схема для создания нового API-ключа."""

    agent_id: UUID = Field(
        ..., description="ID агента, которого будет вызывать данный ключ"
    )
    name: str = Field(
        ...,
        max_length=100,
        description="Название ключа (например, 'Основной сайт')",
        examples=["Основной сайт"],
    )


class KeyCreatedResponse(BaseModel):
    """Схема ответа, содержащая сырой API-ключ.

    Показывается строго ОДИН РАЗ при создании или ротации.
    """

    id: UUID = Field(..., description="ID созданной записи в БД")
    customer_id: UUID = Field(..., description="ID организации (Tenant)")
    public_id: str = Field(..., description="Публичный идентификатор ключа")
    agent_id: UUID = Field(..., description="ID привязанного агента")
    name: str = Field(..., description="Название ключа")
    api_key: str = Field(
        ...,
        description="Сгенерированный API-ключ в формате wgt_live_<public_id>_<secret>. Невозможно восстановить из БД.",
    )


class KeyResponse(BaseModel):
    """Схема для просмотра метаданных ключа (например, в списках)."""

    id: UUID = Field(..., description="ID записи в БД")
    customer_id: UUID = Field(..., description="ID организации (Tenant)")
    public_id: str = Field(..., description="Публичный идентификатор ключа")
    agent_id: UUID = Field(..., description="ID привязанного агента")
    name: str = Field(..., description="Название ключа")

    model_config = {"from_attributes": True}


@router.post(
    "",
    response_model=KeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Выпустить новый API-ключ",
    description="Генерирует уникальный API-ключ для виджета, связывает его с агентом и тенантом. "
    "Возвращает сырой ключ один раз.",
)
async def create_api_key(
    payload: KeyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> dict[str, Any]:
    service = ApiKeyService(db)
    return await service.create_key(
        agent_id=payload.agent_id,
        name=payload.name,
        customer_id=customer_id,
    )


@router.post(
    "/{api_key_id}/rotate",
    response_model=KeyCreatedResponse,
    status_code=status.HTTP_200_OK,
    summary="Ротация API-ключа",
    description="Аннулирует старый API-ключ, генерирует новые public_id и хэш. "
    "Домены белого списка сохраняются за этим ID ключа.",
)
async def rotate_api_key(
    api_key_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> dict[str, Any]:
    service = ApiKeyService(db)
    return await service.rotate_key(api_key_id, customer_id=customer_id)


@router.get(
    "",
    response_model=list[KeyResponse],
    status_code=status.HTTP_200_OK,
    summary="Получить список API-ключей",
    description="Возвращает метаданные всех выпущенных ключей для текущей организации (без секретных хэшей).",
)
async def list_api_keys(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> list[ApiKey]:
    service = ApiKeyService(db)
    keys_sequence = await service.list_keys(customer_id=customer_id)
    return list(keys_sequence)


@router.delete(
    "/{api_key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить API-ключ",
    description="Полностью удаляет ключ доступа. Виджет с этим ключом мгновенно заблокируется на всех доменах.",
)
async def delete_api_key(
    api_key_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> None:
    service = ApiKeyService(db)
    await service.delete_key(api_key_id, customer_id=customer_id)
