"""Управление Managers (сотрудниками) текущей организации.

Все операции выполняются в рамках effective tenant (для admin — выбранной
через X-Tenant-ID организации, для остальных — своей) и требуют capability
users.manage; смена роли — дополнительно roles.manage. Пользователь другой
организации для этих эндпоинтов не существует: ответ 404.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User
from app.schemas.manager import (
    InviteResponse,
    ManagerInviteRequest,
    ManagerInviteResponse,
    ManagerResponse,
    ManagerRoleUpdateRequest,
    ManagerUpdateRequest,
)
from app.services.managers import (
    EmailAlreadyRegisteredError,
    InvalidManagerStateError,
    IssuedInvite,
    ManagerError,
    ManagerNotFoundError,
    ManagerService,
    SelfActionForbiddenError,
)

router = APIRouter(
    prefix="/managers",
    tags=["Managers"],
)


def _http_error(exc: ManagerError) -> HTTPException:
    if isinstance(exc, ManagerNotFoundError):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, SelfActionForbiddenError):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(exc, (EmailAlreadyRegisteredError, InvalidManagerStateError)):
        code = status.HTTP_409_CONFLICT
    else:
        code = status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


def _invite_response(user: User, issued: IssuedInvite) -> ManagerInviteResponse:
    return ManagerInviteResponse(
        manager=ManagerResponse.model_validate(user),
        invite=InviteResponse(invite_url=issued.url, expires_at=issued.expires_at),
    )


@router.get(
    "/",
    summary="Список сотрудников организации",
    description="Возвращает всех сотрудников текущей организации со статусом "
    "доступа и состоянием Telegram-контакта.",
    response_model=list[ManagerResponse],
    status_code=status.HTTP_200_OK,
)
async def list_managers(
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> list[ManagerResponse]:
    users = await ManagerService(db, customer_id, actor).list_all()
    return [ManagerResponse.model_validate(u) for u in users]


@router.post(
    "/invite",
    summary="Пригласить Manager",
    description="Создаёт Manager со статусом invited и выдаёт одноразовую "
    "ссылку-приглашение с ограниченным сроком. Ссылка показывается только "
    "в этом ответе: в БД хранится лишь хэш токена.",
    response_model=ManagerInviteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_manager(
    data: ManagerInviteRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> ManagerInviteResponse:
    try:
        user, issued = await ManagerService(db, customer_id, actor).invite(data)
    except ManagerError as exc:
        raise _http_error(exc)
    return _invite_response(user, issued)


@router.post(
    "/{manager_id}/resend-invite",
    summary="Повторно отправить приглашение",
    description="Выдаёт новую ссылку сотруднику, который ещё не принял "
    "приглашение. Предыдущая ссылка перестаёт работать.",
    response_model=ManagerInviteResponse,
    status_code=status.HTTP_200_OK,
)
async def resend_invite(
    manager_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> ManagerInviteResponse:
    try:
        user, issued = await ManagerService(db, customer_id, actor).resend_invite(
            manager_id
        )
    except ManagerError as exc:
        raise _http_error(exc)
    return _invite_response(user, issued)


@router.patch(
    "/{manager_id}",
    summary="Изменить профиль Manager",
    description="Меняет имя и/или Telegram username. Email и роль этим "
    "запросом не меняются.",
    response_model=ManagerResponse,
    status_code=status.HTTP_200_OK,
)
async def update_manager(
    manager_id: UUID,
    data: ManagerUpdateRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> ManagerResponse:
    try:
        user = await ManagerService(db, customer_id, actor).update_profile(
            manager_id, data
        )
    except ManagerError as exc:
        raise _http_error(exc)
    return ManagerResponse.model_validate(user)


@router.post(
    "/{manager_id}/disable",
    summary="Отключить доступ Manager",
    description="Отключённый сотрудник не получает новый JWT, а выданные "
    "ему токены перестают приниматься сразу. Свою учётную запись "
    "отключить нельзя.",
    response_model=ManagerResponse,
    status_code=status.HTTP_200_OK,
)
async def disable_manager(
    manager_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> ManagerResponse:
    try:
        user = await ManagerService(db, customer_id, actor).disable(manager_id)
    except ManagerError as exc:
        raise _http_error(exc)
    return ManagerResponse.model_validate(user)


@router.post(
    "/{manager_id}/enable",
    summary="Включить доступ Manager",
    description="Возвращает доступ отключённому сотруднику. Если он ещё не "
    "принимал приглашение, вернётся статус invited — понадобится новая "
    "ссылка.",
    response_model=ManagerResponse,
    status_code=status.HTTP_200_OK,
)
async def enable_manager(
    manager_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
) -> ManagerResponse:
    try:
        user = await ManagerService(db, customer_id, actor).enable(manager_id)
    except ManagerError as exc:
        raise _http_error(exc)
    return ManagerResponse.model_validate(user)


@router.patch(
    "/{manager_id}/role",
    summary="Изменить роль сотрудника",
    description="Требует capability roles.manage (помимо users.manage). "
    "Свою роль менять нельзя.",
    response_model=ManagerResponse,
    status_code=status.HTTP_200_OK,
)
async def change_manager_role(
    manager_id: UUID,
    data: ManagerRoleUpdateRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.USERS_MANAGE)),
    _: User = Depends(require_capability(Capability.ROLES_MANAGE)),
) -> ManagerResponse:
    try:
        user = await ManagerService(db, customer_id, actor).change_role(
            manager_id, data.role
        )
    except ManagerError as exc:
        raise _http_error(exc)
    return ManagerResponse.model_validate(user)
