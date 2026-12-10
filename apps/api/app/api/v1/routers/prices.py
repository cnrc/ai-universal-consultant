from datetime import datetime, timezone
from uuid import UUID

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_effective_customer_id,
    get_db,
    get_price_import_service,
    require_capability,
)
from app.core.capabilities import Capability
from app.core.enums import (
    PriceImportState,
    TaskStatus,
    TaskStage,
    to_task_status,
)
from app.models.phase2 import User
from app.models.pricing import PriceImport
from app.repositories.pricing import (
    PriceItemRepository,
    ProductRepository,
    ServiceRepository,
)
from app.repositories.tasks import AsyncTaskRepository
from app.schemas.pricing import (
    PriceImportConfirmResponse,
    PriceImportPreviewResponse,
    PriceImportRowError,
    PriceImportStatus,
    PriceItemCreate,
    PriceItemResponse,
    PriceItemUpdate,
)
from app.services.price_import.service import PriceImportService
from app.services.pricing import PriceLookupService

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


def _preview_response(record: PriceImport) -> PriceImportPreviewResponse:
    state = PriceImportState(record.state)
    expired = state == PriceImportState.PREVIEWED and record.expires_at <= datetime.now(
        timezone.utc
    )
    return PriceImportPreviewResponse(
        import_id=record.id,
        file_name=record.file_name,
        state=state,
        total_rows=record.total_rows,
        new_rows=record.new_rows,
        update_rows=record.update_rows,
        error_rows=record.error_rows,
        errors=[PriceImportRowError(**e) for e in record.errors or []],
        errors_truncated=record.errors_truncated,
        ignored_columns=record.ignored_columns or [],
        can_confirm=(
            record.error_rows == 0
            and not expired
            and state in (PriceImportState.PREVIEWED, PriceImportState.FAILED)
        ),
        expires_at=record.expires_at,
        task_id=record.task_id,
    )


@router.post(
    "/imports",
    response_model=PriceImportPreviewResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Загрузить .xlsx прайс-лист и получить preview",
    description=(
        "Принимает локальный .xlsx (multipart/form-data, поле `file`), разбирает и "
        "валидирует его и возвращает preview: число новых, обновляемых и ошибочных "
        "строк (ошибки — с номером строки и колонкой). Данные прайса НЕ изменяются "
        "до подтверждения (`POST /prices/imports/{import_id}/confirm`)."
    ),
)
async def upload_price_import(
    file: UploadFile = File(..., description="Файл .xlsx по шаблону прайса"),
    customer_id: UUID = Depends(get_effective_customer_id),
    user: User = Depends(require_capability(Capability.PRICING_WRITE)),
    service: PriceImportService = Depends(get_price_import_service),
) -> PriceImportPreviewResponse:
    record = await service.upload(customer_id=customer_id, user_id=user.id, file=file)
    return _preview_response(record)


@router.get(
    "/imports/{import_id}",
    response_model=PriceImportPreviewResponse,
    summary="Получить preview и состояние импорта",
)
async def get_price_import(
    import_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PRICING_READ)),
    service: PriceImportService = Depends(get_price_import_service),
) -> PriceImportPreviewResponse:
    record = await service.get(customer_id=customer_id, import_id=import_id)
    return _preview_response(record)


@router.post(
    "/imports/{import_id}/confirm",
    response_model=PriceImportConfirmResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Подтвердить импорт",
    description=(
        "Ставит запись прайса в очередь `imports`. Импорт возможен только если в "
        "файле нет ошибок: частичный импорт не выполняется. Повторный вызов "
        "возвращает ту же задачу. Статус: `GET /prices/import/{task_id}`."
    ),
)
async def confirm_price_import(
    import_id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PRICING_WRITE)),
    service: PriceImportService = Depends(get_price_import_service),
) -> PriceImportConfirmResponse:
    record, task_id = await service.confirm(
        customer_id=customer_id, import_id=import_id
    )
    return PriceImportConfirmResponse(
        import_id=record.id,
        task_id=task_id,
        status=TaskStatus.PENDING,
        state=PriceImportState(record.state),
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
            status=to_task_status(task_result.status),
            result=task_result.result if task_result.ready() else None,
            error=str(task_result.info) if task_result.failed() else None,
        )
    if task.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Task not found")
    return PriceImportStatus(
        task_id=task.id,
        status=TaskStatus(task.status),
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
