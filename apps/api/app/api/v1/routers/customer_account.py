from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_current_user,
    require_admin,
    get_effective_customer_id,
)
from app.schemas.customer_account import (
    CustomerAccountCreateWithManager,
    CustomerAccountUpdate,
    CustomerAccountResponse,
    CustomerAccountWithManagerResponse,
)
from app.schemas.manager import InviteResponse, ManagerResponse
from app.services.customer_account import (
    CustomerAccountService,
    OrganizationNameTakenError,
)
from app.services.managers import EmailAlreadyRegisteredError
from app.models.phase2 import Agent, User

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

    # Один group-by запрос вместо N запросов /agents/?customer_id=... с фронта.
    rows = await db.execute(
        select(Agent.customer_id, func.count(Agent.id)).group_by(Agent.customer_id)
    )
    counts = {customer_id: int(count) for customer_id, count in rows.all()}

    return [
        CustomerAccountResponse.model_validate(account).model_copy(
            update={"agents_count": counts.get(account.id, 0)}
        )
        for account in accounts
    ]


@router.post(
    "/",
    summary="Создать организацию вместе с первым Manager",
    description=(
        "Только для admin. В одной транзакции создаёт организацию-тенанта "
        "и её первого Manager (статус invited). Постоянный пароль не "
        "выдаётся: в ответе приходит одноразовая ссылка-приглашение с "
        "ограниченным сроком, по ней Manager сам задаёт пароль. Ссылка "
        "показывается только в этом ответе. При любой ошибке "
        "(в т.ч. занятый email) организация не создаётся."
    ),
    response_model=CustomerAccountWithManagerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    data: CustomerAccountCreateWithManager,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
) -> CustomerAccountWithManagerResponse:
    service = CustomerAccountService(db)
    try:
        account, manager, issued = await service.create_with_first_manager(
            data, actor=admin
        )
    except OrganizationNameTakenError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    return CustomerAccountWithManagerResponse(
        **CustomerAccountResponse.model_validate(account).model_dump(),
        first_manager=ManagerResponse.model_validate(manager),
        invite=InviteResponse(invite_url=issued.url, expires_at=issued.expires_at),
    )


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
