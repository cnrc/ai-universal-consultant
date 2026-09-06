from uuid import UUID
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, get_effective_customer_id, require_capability
from app.core.capabilities import Capability
from app.models.phase2 import User, ApiKeyDomain
from app.services.api_key import ApiKeyService

router = APIRouter(tags=["Widget Domains Whitelist"])


class DomainBase(BaseModel):
    domain_name: str = Field(
        ...,
        max_length=255,
        description="Разрешенный домен (например, example.com)",
        examples=["example.com"],
    )


class DomainCreate(DomainBase):
    api_key_id: UUID = Field(
        ..., description="ID API-ключа, к которому привязывается домен"
    )


class DomainUpdate(DomainBase):
    pass


class DomainResponse(DomainBase):
    id: UUID = Field(..., description="ID записи домена")
    customer_id: UUID = Field(..., description="ID организации (Tenant)")
    api_key_id: UUID = Field(..., description="ID API-ключа")

    model_config = {"from_attributes": True}


@router.post(
    "",
    response_model=DomainResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить домен в белый список",
    description="Добавляет разрешенный веб-сайт для конкретного API-ключа. Доступно только администраторам тенанта.",
)
async def create_domain(
    payload: DomainCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> ApiKeyDomain:
    service = ApiKeyService(db)
    return await service.add_domain(
        api_key_id=payload.api_key_id,
        domain_name=payload.domain_name,
        customer_id=customer_id,
    )


@router.get(
    "/by-key/{api_key_id}",
    response_model=list[DomainResponse],
    status_code=status.HTTP_200_OK,
    summary="Получить список доменов ключа",
    description="Возвращает все домены из белого списка, привязанные к указанному API-ключу текущей организации.",
)
async def get_domains(
    api_key_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> list[ApiKeyDomain]:
    service = ApiKeyService(db)
    domains_sequence = await service.list_domains(api_key_id, customer_id=customer_id)
    return list(domains_sequence)


@router.patch(
    "/{domain_id}",
    response_model=DomainResponse,
    status_code=status.HTTP_200_OK,
    summary="Изменить имя домена",
    description="Обновляет имя разрешенного домена по его ID в рамках текущего тенанта.",
)
async def update_domain(
    domain_id: UUID,
    payload: DomainUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> ApiKeyDomain:
    service = ApiKeyService(db)
    return await service.update_domain(
        domain_id=domain_id,
        domain_name=payload.domain_name,
        customer_id=customer_id,
    )


@router.delete(
    "/{domain_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить домен из белого списка",
    description="Удаляет домен по его ID. Виджет на этом сайте мгновенно перестанет работать.",
)
async def delete_domain(
    domain_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
    customer_id: UUID = Depends(get_effective_customer_id),
) -> None:
    service = ApiKeyService(db)
    await service.remove_domain(domain_id, customer_id=customer_id)
