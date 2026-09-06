from uuid import UUID
from typing import List

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_effective_customer_id,
    get_db,
    require_capability,
)
from app.core.capabilities import Capability
from app.core.enums import (
    ProcessingStatus,
    TaskStage,
    TaskType,
    to_processing_status,
)
from app.models.phase2 import User
from app.repositories.pricing import (
    PriceItemRepository,
    ProductRepository,
    ServiceRepository,
)
from app.repositories.tasks import AsyncTaskRepository
from app.schemas.pricing import (
    PriceImportRequest,
    PriceImportResponse,
    PriceImportStatus,
    PriceItemCreate,
    PriceItemResponse,
    PriceItemUpdate,
)
from app.schemas.customer_account import (
    AllowedImportUrlCreate,
)
from app.services.customer_account import CustomerAccountService
from app.services.pricing import PriceLookupService
from app.tasks.prices import import_pricelist
from app.tasks.tracker import record_task_enqueued

router = APIRouter(prefix="/prices", tags=["prices"])


@router.post(
    "",
    response_model=PriceItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать цену",
)
async def create_price(
    price: PriceItemCreate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> PriceItemResponse:
    if not price.product_id and not price.service_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either product_id or service_id must be provided",
        )

    if price.product_id and price.service_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only one of product_id or service_id can be provided",
        )

    if price.product_id:
        product_repo = ProductRepository(db)
        product = await product_repo.get_by_id(price.product_id, customer_id)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )

    if price.service_id:
        service_repo = ServiceRepository(db)
        service = await service_repo.get_by_id(price.service_id, customer_id)
        if not service:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Service not found",
            )

    repo = PriceItemRepository(db)
    if price.product_id:
        existing = await repo.get_by_product(price.product_id, customer_id)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Price for this product already exists. Use PATCH to update.",
            )

    if price.service_id:
        existing = await repo.get_by_service(price.service_id, customer_id)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Price for this service already exists. Use PATCH to update.",
            )

    created_price = await repo.create(
        customer_id=customer_id,
        **price.model_dump(),
    )
    return PriceItemResponse.model_validate(created_price)


@router.get(
    "",
    response_model=list[PriceItemResponse],
    summary="Получить список цен",
)
async def list_prices(
    skip: int = Query(0, ge=0, description="Сколько пропустить"),
    limit: int = Query(100, ge=1, le=1000, description="Сколько вернуть"),
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> list[PriceItemResponse]:
    repo = PriceItemRepository(db)
    prices = await repo.list_by_customer(customer_id, skip=skip, limit=limit)
    return [PriceItemResponse.model_validate(p) for p in prices]


@router.post(
    "/import",
    response_model=PriceImportResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Импортировать прайс-лист",
)
async def import_price_list(
    request: PriceImportRequest,
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> PriceImportResponse:
    task = import_pricelist.delay(str(customer_id), request.file_url)
    await record_task_enqueued(
        task.id,
        TaskType.PRICE_IMPORT,
        customer_id,
        resource_id=request.file_url,
    )

    return PriceImportResponse(
        task_id=task.id,
        status=ProcessingStatus.PENDING,
    )


@router.get(
    "/import/{task_id}",
    response_model=PriceImportStatus,
    summary="Проверить статус импорта",
)
async def get_import_status(
    task_id: str,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> PriceImportStatus:
    task = await AsyncTaskRepository(db).get(task_id)
    task_result = AsyncResult(task_id)
    if task is None:
        return PriceImportStatus(
            task_id=task_id,
            status=to_processing_status(task_result.status),
            result=task_result.result if task_result.ready() else None,
            error=str(task_result.info) if task_result.failed() else None,
        )
    if task.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Task not found")
    return PriceImportStatus(
        task_id=task.id,
        status=ProcessingStatus(task.status),
        progress=task.progress,
        stage=TaskStage(task.stage) if task.stage else None,
        error_code=task.error_code,
        result=task_result.result if task_result.ready() else None,
        error=(
            task.error_message
            if task.status == "failed"
            else (str(task_result.info) if task_result.failed() else None)
        ),
    )


@router.get(
    "/lookup/pricelist",
    summary="Получить полный прайс-лист",
)
async def get_full_pricelist(
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> dict:
    service = PriceLookupService(db)
    return await service.get_full_pricelist(customer_id)


@router.get(
    "/lookup/product/{sku}",
    summary="Найти цену товара по артикулу",
)
async def lookup_product_price(
    sku: str,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> dict:
    service = PriceLookupService(db)
    result = await service.get_product_price(customer_id, sku)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product with SKU '{sku}' not found",
        )
    return result


@router.get(
    "/lookup/service/{name}",
    summary="Найти цену услуги по названию",
)
async def lookup_service_price(
    name: str,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> dict:
    service = PriceLookupService(db)
    result = await service.get_service_price(customer_id, name)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service with name '{name}' not found",
        )
    return result


@router.get(
    "/lookup/search",
    summary="Универсальный поиск цены",
)
async def search_price(
    query: str = Query(..., description="SKU товара или название услуги"),
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> dict:
    service = PriceLookupService(db)
    result = await service.search_price(customer_id, query)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Price not found for query: {query}",
        )
    return result


@router.get(
    "/allowed-import-urls",
    summary="Получить список разрешенных URL для импорта",
    description="Возвращает список URL, с которых разрешен импорт.",
    status_code=status.HTTP_200_OK,
)
async def get_allowed_import_urls(
    customer_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> List[str]:
    """Получить список разрешенных URL для импорта"""
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access organization you are not currently viewing",
        )

    service = CustomerAccountService(db)

    account = await service.get(customer_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found",
        )

    return await service.get_allowed_import_urls(customer_id)


@router.get(
    "/whitelist",
    summary="Получить список разрешенных URL для импорта",
    description="Возвращает список URL, с которых разрешен импорт для текущей организации.",
    response_model=List[str],
    status_code=status.HTTP_200_OK,
)
async def get_whitelist(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> List[str]:
    """Получить список разрешенных URL для текущей организации."""
    service = CustomerAccountService(db)
    return await service.get_allowed_import_urls(effective_customer_id)


@router.post(
    "/whitelist",
    summary="Добавить URL в список разрешенных",
    description="Добавляет новый URL в список разрешенных для текущей организации.",
    status_code=status.HTTP_201_CREATED,
)
async def add_to_whitelist(
    data: AllowedImportUrlCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> dict:
    """Добавить URL в список разрешенных."""
    service = CustomerAccountService(db)

    try:
        added = await service.add_allowed_import_url(effective_customer_id, data.url)

        if not added:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"URL '{data.url}' already exists in allowed list",
            )

        return {"url": data.url, "message": "URL added successfully"}

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )


@router.delete(
    "/whitelist",
    summary="Удалить URL из списка разрешенных",
    description="Удаляет URL из списка разрешенных для текущей организации.",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_from_whitelist(
    domain: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> None:
    """Удалить URL из списка разрешенных."""
    service = CustomerAccountService(db)

    try:
        deleted = await service.delete_allowed_import_url(effective_customer_id, domain)

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"URL '{domain}' not found in allowed list",
            )

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )


@router.get(
    "/{price_id}",
    response_model=PriceItemResponse,
    summary="Получить цену по ID",
)
async def get_price(
    price_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
) -> PriceItemResponse:
    repo = PriceItemRepository(db)
    price = await repo.get_by_id(price_id, customer_id)
    if not price:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Price not found",
        )
    return PriceItemResponse.model_validate(price)


@router.patch(
    "/{price_id}",
    response_model=PriceItemResponse,
    summary="Обновить цену",
)
async def update_price(
    price_id: UUID,
    price_update: PriceItemUpdate,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> PriceItemResponse:
    repo = PriceItemRepository(db)
    existing = await repo.get_by_id(price_id, customer_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Price not found",
        )

    update_data = price_update.model_dump(exclude_unset=True)
    if not update_data:
        return PriceItemResponse.model_validate(existing)

    updated_price = await repo.update(price_id, customer_id, **update_data)
    return PriceItemResponse.model_validate(updated_price)


@router.delete(
    "/{price_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить цену",
)
async def delete_price(
    price_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
) -> None:
    repo = PriceItemRepository(db)
    deleted = await repo.delete(price_id, customer_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Price not found",
        )
