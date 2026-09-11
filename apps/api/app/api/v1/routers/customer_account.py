from uuid import UUID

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
    description="Admin — любую (в рамках эффективного tenant), manager — только свою организацию.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_200_OK,
)
async def get_customer(
    customer_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> CustomerAccountResponse:
    # Осознанное исключение из capability-модели (см. app.core.capabilities):
    # чтение/редактирование ПРОФИЛЯ СВОЕЙ ЖЕ организации (название,
    # описание, статус) не гейтится отдельной capability — это разрешено
    # любому аутентифицированному пользователю в пределах его собственного
    # tenant. Защита от cross-tenant доступа обеспечивается не capability,
    # а сравнением `customer_id` (из path) с `effective_customer_id`
    # (из авторизации): подмена ID организации в URL не даёт доступа к
    # чужому tenant — см. tests/unit/test_capabilities.py::
    # TestCustomerIdCannotBeSpoofed для path/query/body сценариев.
    # Полное кросс-tenant управление организациями (list/create/delete)
    # остаётся исключительно admin-функционалом (require_admin ниже).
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
    description="Admin — любую (в рамках эффективного tenant), manager — только свою организацию.",
    response_model=CustomerAccountResponse,
    status_code=status.HTTP_200_OK,
)
async def update_customer(
    customer_id: UUID,
    data: CustomerAccountUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    effective_customer_id: UUID = Depends(get_effective_customer_id),
) -> CustomerAccountResponse:
    # См. комментарий в get_customer выше: сознательное исключение из
    # capability-модели, а не пропущенная проверка. customer_id в path
    # не может использоваться для записи в чужой tenant — сравнение с
    # effective_customer_id (полученным только из авторизации) исключает
    # подмену ID организации.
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
