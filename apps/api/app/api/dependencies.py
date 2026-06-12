"""
Модуль общих зависимостей (Dependency Injection) приложения.

Предоставляет фабрики и функции-стражники для FastAPI, используемые
для проверки JWT токенов, авторизации ролей и работы со слоем данных.
"""

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError

from app.core.config import settings

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    """
    Декодирует и валидирует JWT токен. Возвращает payload текущего пользователя.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        
        user_id: str = payload.get("sub")
        role: str = payload.get("role")
        customer_id: int = payload.get("customer_id")
        
        if user_id is None or role is None or customer_id is None:
            raise credentials_exception
            
        return {"id": user_id, "role": role, "customer_id": customer_id}
        
    except InvalidTokenError:
        raise credentials_exception


async def get_current_customer_id(current_user: dict = Depends(get_current_user)) -> int:
    """
    Извлекает customer_id из валидированного токена.
    """
    return current_user["customer_id"]


async def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    """
    Проверяет наличие роли 'admin' у текущего пользователя.
    """
    if current_user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions. Admin role required."
        )
    return current_user


async def require_manager_or_admin(current_user: dict = Depends(get_current_user)) -> dict:
    """
    Проверяет наличие роли 'admin' или 'manager' у текущего пользователя.
    """
    if current_user["role"] not in ["admin", "manager"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Manager or Admin role required."
        )
    return current_user