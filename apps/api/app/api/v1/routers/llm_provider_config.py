from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.integrations.llm import get_supported_provider_types
from app.schemas.llm_provider_config import (
    LlmProviderConfigCreate,
    LlmProviderConfigUpdate,
    LlmProviderConfigResponse,
    SupportedProviderType,
)
from app.services.llm_provider_config import LlmProviderConfigService
from app.models.phase2 import User

router = APIRouter(
    prefix="/llm-provider-configs",
    tags=["LLM Provider Configs"],
)


@router.get(
    "/supported-types",
    summary="Список поддерживаемых типов провайдеров",
    description=(
        "Возвращает реестр реально реализованных LLM-адаптеров (не зависит "
        "от того, есть ли уже созданные конфигурации у текущей организации — "
        "поэтому доступен и на пустом tenant для создания первого провайдера). "
        "Список может быть сужен через env SUPPORTED_LLM_PROVIDERS, но не "
        "расширен сверх реально реализованных адаптеров."
    ),
    response_model=list[SupportedProviderType],
    status_code=status.HTTP_200_OK,
)
async def list_supported_provider_types(
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> list[SupportedProviderType]:
    return [
        SupportedProviderType(value=key, label=label)
        for key, label in get_supported_provider_types().items()
    ]


@router.get(
    "/",
    summary="Список конфигураций LLM",
    description="Возвращает список конфигураций LLM провайдеров текущей организации.",
    response_model=list[LlmProviderConfigResponse],
    status_code=status.HTTP_200_OK,
)
async def list_llm_provider_configs(
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> list[LlmProviderConfigResponse]:
    service = LlmProviderConfigService(db, customer_id)
    configs = await service.list()
    return [LlmProviderConfigResponse.model_validate(c) for c in configs]


@router.post(
    "/",
    summary="Создать конфигурацию LLM",
    description="Создаёт новую конфигурацию LLM провайдера. API-ключ будет зашифрован при хранении.",
    response_model=LlmProviderConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_llm_provider_config(
    data: LlmProviderConfigCreate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> LlmProviderConfigResponse:
    service = LlmProviderConfigService(db, customer_id)
    config = await service.create(data)
    return LlmProviderConfigResponse.model_validate(config)


@router.get(
    "/{config_id}",
    summary="Получить конфигурацию LLM",
    description="Возвращает конфигурацию LLM провайдера по ID (только из своей организации).",
    response_model=LlmProviderConfigResponse,
    status_code=status.HTTP_200_OK,
)
async def get_llm_provider_config(
    config_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> LlmProviderConfigResponse:
    service = LlmProviderConfigService(db, customer_id)
    config = await service.get(config_id)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM provider config not found",
        )
    return LlmProviderConfigResponse.model_validate(config)


@router.patch(
    "/{config_id}",
    summary="Обновить конфигурацию LLM",
    description="Обновляет конфигурацию LLM провайдера. Если передан api_key_plaintext — он будет перезашифрован.",
    response_model=LlmProviderConfigResponse,
    status_code=status.HTTP_200_OK,
)
async def update_llm_provider_config(
    config_id: UUID,
    data: LlmProviderConfigUpdate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> LlmProviderConfigResponse:
    service = LlmProviderConfigService(db, customer_id)
    config = await service.update(config_id, data)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM provider config not found",
        )
    return LlmProviderConfigResponse.model_validate(config)


@router.delete(
    "/{config_id}",
    summary="Удалить конфигурацию LLM",
    description="Удаляет конфигурацию LLM провайдера (только из своей организации).",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_llm_provider_config(
    config_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> None:
    service = LlmProviderConfigService(db, customer_id)
    deleted = await service.delete(config_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM provider config not found",
        )
