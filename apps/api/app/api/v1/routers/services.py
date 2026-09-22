"""
API endpoints для работы с услугами.
"""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_effective_customer_id,
    get_db,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User
from app.repositories.pricing import ServiceRepository
from app.schemas.pricing import ServiceCreate, ServiceResponse, ServiceUpdate

router = APIRouter(prefix="/services", tags=["services"])


@router.post(
    "",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать услугу",
)
async def create_service(
    service: ServiceCreate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> ServiceResponse:
    """Создать новую услугу в прайс-листе."""
    repo = ServiceRepository(db)
    existing = await repo.get_by_name(service.name, customer_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Service with name '{service.name}' already exists",
        )

    created_service = await repo.create(
        customer_id=customer_id,
        **service.model_dump(),
    )
    return ServiceResponse.model_validate(created_service)


@router.get(
    "",
    response_model=list[ServiceResponse],
    summary="Получить список услуг",
)
async def list_services(
    skip: int = Query(0, ge=0, description="Сколько пропустить"),
    limit: int = Query(100, ge=1, le=1000, description="Сколько вернуть"),
    category: Optional[str] = Query(None, description="Фильтр по категории"),
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> list[ServiceResponse]:
    """Получить список услуг клиента."""
    repo = ServiceRepository(db)
    services = await repo.list_by_customer(
        customer_id, skip=skip, limit=limit, category=category
    )
    return [ServiceResponse.model_validate(s) for s in services]


@router.get(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Получить услугу по ID",
)
async def get_service(
    service_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> ServiceResponse:
    """Получить услугу по ID."""
    repo = ServiceRepository(db)
    service = await repo.get_by_id(service_id, customer_id)
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    return ServiceResponse.model_validate(service)


@router.patch(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Обновить услугу",
)
async def update_service(
    service_id: UUID,
    service_update: ServiceUpdate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> ServiceResponse:
    """Обновить услугу."""
    repo = ServiceRepository(db)
    existing = await repo.get_by_id(service_id, customer_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )

    update_data = service_update.model_dump(exclude_unset=True)
    if not update_data:
        return ServiceResponse.model_validate(existing)

    # Проверяем уникальность названия при его изменении
    if "name" in update_data:
        name_conflict = await repo.get_by_name(update_data["name"], customer_id)
        if name_conflict and name_conflict.id != service_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service with name '{update_data['name']}' already exists",
            )

    updated_service = await repo.update(service_id, customer_id, **update_data)
    return ServiceResponse.model_validate(updated_service)


@router.delete(
    "/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить услугу",
)
async def delete_service(
    service_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> None:
    """Удалить услугу."""
    repo = ServiceRepository(db)
    deleted = await repo.delete(service_id, customer_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
