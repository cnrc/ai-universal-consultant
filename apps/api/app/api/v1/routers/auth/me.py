from uuid import UUID
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.dependencies import get_current_user
from app.core.capabilities import get_capabilities_for_role
from app.models.phase2 import User


class UserResponse(BaseModel):
    """Схема ответа с данными профиля текущего пользователя.

    Исключает из выдачи password_hash для безопасности.
    """

    id: UUID = Field(..., description="Уникальный идентификатор пользователя")
    customer_id: UUID = Field(..., description="Идентификатор организации (тенанта)")
    email: EmailStr = Field(..., description="Электронная почта пользователя")
    role: str = Field(
        ..., description="Роль пользователя в системе (admin или manager)"
    )
    capabilities: list[str] = Field(
        default_factory=list,
        description=(
            "Возможности, доступные роли пользователя. Вычисляются на backend "
            "из фиксированного соответствия role -> capabilities и "
            "используются на frontend ИСКЛЮЧИТЕЛЬНО для построения интерфейса "
            "(скрытие пунктов меню, недоступные действия). Реальная проверка "
            "прав на любое действие всегда выполняется на backend заново — "
            "это поле нельзя рассматривать как механизм авторизации."
        ),
    )

    model_config = ConfigDict(from_attributes=True)


router = APIRouter()


@router.get(
    "/me",
    summary="Получить профиль текущего сотрудника",
    description="Декодирует JWT-токен из заголовка Authorization "
    "и возвращает данные авторизованного пользователя вместе с его capabilities.",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    tags=["Current User"],
)
async def read_user_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    capabilities = sorted(c.value for c in get_capabilities_for_role(current_user.role))
    return UserResponse(
        id=current_user.id,
        customer_id=current_user.customer_id,
        email=current_user.email,
        role=current_user.role,
        capabilities=capabilities,
    )
