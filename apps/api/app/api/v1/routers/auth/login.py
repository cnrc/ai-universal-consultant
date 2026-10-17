from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.api.dependencies import get_db
from app.models.phase2 import User


class TokenResponse(BaseModel):
    """Схема ответа при успешном входе.

    Возвращает сгенерированный JWT-токен авторизации.
    """

    access_token: str = Field(
        ..., description="JWT access токен для доступа к защищенным эндпоинтам"
    )
    token_type: str = Field(default="bearer", description="Тип токена авторизации")


router = APIRouter()


@router.post(
    "/login",
    summary="Вход в админ-панель",
    description="Принимает email (в поле username) и пароль. "
    "Проверяет учетные данные в базе данных и выдает JWT access токен.",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    tags=["Authentication"],
)
async def login_access_token(
    db: AsyncSession = Depends(get_db), form_data: OAuth2PasswordRequestForm = Depends()
) -> TokenResponse:
    # Email хранится в нижнем регистре, поэтому сравниваем без учёта регистра.
    result = await db.execute(
        select(User).where(func.lower(User.email) == form_data.username.strip().lower())
    )
    user = result.scalars().first()

    # Приглашённый, но не активировавшийся сотрудник пароля не имеет
    # (password_hash IS NULL) — для него это обычный неверный логин.
    if (
        not user
        or user.password_hash is None
        or not verify_password(form_data.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Неверный email или пароль"
        )

    # Отключённому сотруднику JWT не выдаётся. Отдельное сообщение
    # показываем только после успешной проверки пароля — так статус
    # аккаунта не раскрывается тому, кто пароля не знает.
    if not user.can_authenticate:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ отключён. Обратитесь к администратору организации.",
        )

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        },
        expires_delta=access_token_expires,
    )

    return TokenResponse(access_token=access_token, token_type="bearer")
