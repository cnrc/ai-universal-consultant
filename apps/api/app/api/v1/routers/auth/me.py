from uuid import UUID
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.dependencies import get_current_user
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

    model_config = ConfigDict(from_attributes=True)


router = APIRouter()


@router.get(
    "/me",
    summary="Получить профиль текущего сотрудника",
    description="Декодирует JWT-токен из заголовка Authorization "
    "и возвращает данные авторизованного пользователя.",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    tags=["Current User"],
)
async def read_user_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)
