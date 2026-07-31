from uuid import UUID
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_current_user,
    require_admin,
    get_effective_customer_id,
)
from app.schemas.customer_account import (
    CustomerAccountCreate,
    CustomerAccountUpdate,
    CustomerAccountResponse,
)
from app.schemas.customer_account import (
    CustomerAccountCreate,
    CustomerAccountUpdate,
    CustomerAccountResponse,
    AllowedImportUrlCreate,
    AllowedImportUrlDelete,
)
from app.services.customer_account import CustomerAccountService
from app.models.phase2 import User

router = APIRouter(
    prefix="/customers",
    tags=["Customer Accounts"],
)


@router.get(
    "/me",
    summary="Получить свою организацию",
    description="Возвращает организацию (tenant) текущего аутентифицированного пользователя.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_200_OK,
)
async def get_my_customer(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CustomerAccountResponse:
    service = CustomerAccountService(db)
    account = await service.get(current_user.customer_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found",
        )
    return CustomerAccountResponse.model_validate(account)


@router.get(
    "/",
    summary="Список всех организаций",
    description="Только для admin. Возвращает список всех организаций.",
    response_model=list[CustomerAccountResponse],
    status_code=status.HTTP_200_OK,
)
async def list_customers(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[CustomerAccountResponse]:
    service = CustomerAccountService(db)
    accounts = await service.list()
    return [CustomerAccountResponse.model_validate(a) for a in accounts]


@router.post(
    "/",
    summary="Создать организацию",
    description="Только для admin. Создаёт новую организацию-тенанта.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    data: CustomerAccountCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> CustomerAccountResponse:
    service = CustomerAccountService(db)
    account = await service.create(data)
    return CustomerAccountResponse.model_validate(account)


@router.get(
    "/{customer_id}",
    summary="Получить организацию по ID",
    description="Только для admin.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_200_OK,
)
async def get_customer(
    customer_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> CustomerAccountResponse:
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
    return CustomerAccountResponse.model_validate(account)


@router.patch(
    "/{customer_id}",
    summary="Обновить организацию",
    description="Только для admin.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_200_OK,
)
async def update_customer(
    customer_id: UUID,
    data: CustomerAccountUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> CustomerAccountResponse:
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot update organization you are not currently viewing",
        )
    service = CustomerAccountService(db)
    account = await service.update(customer_id, data)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found",
        )
    return CustomerAccountResponse.model_validate(account)


@router.delete(
    "/{customer_id}",
    summary="Удалить организацию",
    description="Только для admin. Удаляет организацию и все связанные данные.",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_customer(
    customer_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> None:
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete organization you are not currently viewing",
        )
    service = CustomerAccountService(db)
    deleted = await service.delete(customer_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found",
        )

@router.get(
    "/{customer_id}/allowed-import-urls",
    summary="Получить список разрешенных URL для импорта",
    description="Только для admin. Возвращает список URL, с которых разрешен импорт.",
    status_code=status.HTTP_200_OK,
)
async def get_allowed_import_urls(
    customer_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> List[str]:
    """Получить список разрешенных URL для импорта"""
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access organization you are not currently viewing",
        )
    
    service = CustomerAccountService(db)
    
    # Проверяем, существует ли организация
    account = await service.get(customer_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found",
        )
    
    return await service.get_allowed_import_urls(customer_id)


@router.post(
    "/{customer_id}/allowed-import-urls",
    summary="Добавить URL в список разрешенных",
    description="Только для admin. Добавляет новый URL в список разрешенных для импорта.",
    status_code=status.HTTP_201_CREATED,
)
async def add_allowed_import_url(
    customer_id: UUID,
    data: AllowedImportUrlCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> dict:
    """Добавить URL в список разрешенных"""
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access organization you are not currently viewing",
        )
    
    service = CustomerAccountService(db)
    
    try:
        added = await service.add_allowed_import_url(customer_id, data.url)
        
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
    "/{customer_id}/allowed-import-urls",
    summary="Удалить URL из списка разрешенных",
    description="Только для admin. Удаляет URL из списка разрешенных для импорта.",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_allowed_import_url(
    customer_id: UUID,
    data: AllowedImportUrlDelete,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> None:
    """Удалить URL из списка разрешенных"""
    if customer_id != effective_customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access organization you are not currently viewing",
        )
    
    service = CustomerAccountService(db)
    
    try:
        deleted = await service.delete_allowed_import_url(customer_id, data.url)
        
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"URL '{data.url}' not found in allowed list",
            )
    
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )