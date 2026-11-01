from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.schemas.manager import AcceptInviteRequest, AcceptInviteResponse
from app.services.managers import ManagerError, accept_invite

router = APIRouter()


@router.post(
    "/invite/accept",
    summary="Принять приглашение и задать пароль",
    description="Публичный эндпоинт: авторизацией служит одноразовый токен "
    "из ссылки-приглашения. Токен действует один раз и ограниченное время. "
    "После успеха в систему нужно войти обычным способом (JWT здесь не "
    "выдаётся). Любая причина отказа (неверный, использованный, отозванный "
    "или истёкший токен) возвращает одинаковый ответ.",
    response_model=AcceptInviteResponse,
    status_code=status.HTTP_200_OK,
    tags=["Authentication"],
)
async def accept_manager_invite(
    data: AcceptInviteRequest,
    db: AsyncSession = Depends(get_db),
) -> AcceptInviteResponse:
    try:
        await accept_invite(db, data.token, data.password)
    except ManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return AcceptInviteResponse()
