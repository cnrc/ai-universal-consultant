"""
API endpoints для работы с товарами.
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
from app.repositories.pricing import ProductRepository
from app.schemas.pricing import ProductCreate, ProductResponse, ProductUpdate

router = APIRouter(prefix="/products", tags=["products"])


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать товар",
)
async def create_product(
    product: ProductCreate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> ProductResponse:
    """Создать новый товар в прайс-листе."""
    repo = ProductRepository(db)
    existing = await repo.get_by_sku(product.sku, customer_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Product with SKU '{product.sku}' already exists",
        )

    created_product = await repo.create(
        customer_id=customer_id,
        **product.model_dump(),
    )
    return ProductResponse.model_validate(created_product)


@router.get(
    "",
    response_model=list[ProductResponse],
    summary="Получить список товаров",
)
async def list_products(
    skip: int = Query(0, ge=0, description="Сколько пропустить"),
    limit: int = Query(100, ge=1, le=1000, description="Сколько вернуть"),
    category: Optional[str] = Query(None, description="Фильтр по категории"),
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> list[ProductResponse]:
    """Получить список товаров клиента."""
    repo = ProductRepository(db)
    products = await repo.list_by_customer(
        customer_id, skip=skip, limit=limit, category=category
    )
    return [ProductResponse.model_validate(p) for p in products]


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Получить товар по ID",
)
async def get_product(
    product_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> ProductResponse:
    """Получить товар по ID."""
    repo = ProductRepository(db)
    product = await repo.get_by_id(product_id, customer_id)
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
    return ProductResponse.model_validate(product)


@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Обновить товар",
)
async def update_product(
    product_id: UUID,
    product_update: ProductUpdate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> ProductResponse:
    """Обновить товар."""
    repo = ProductRepository(db)
    existing = await repo.get_by_id(product_id, customer_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    update_data = product_update.model_dump(exclude_unset=True)
    if not update_data:
        return ProductResponse.model_validate(existing)

    updated_product = await repo.update(product_id, customer_id, **update_data)
    return ProductResponse.model_validate(updated_product)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить товар",
)
async def delete_product(
    product_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> None:
    """Удалить товар."""
    repo = ProductRepository(db)
    deleted = await repo.delete(product_id, customer_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
