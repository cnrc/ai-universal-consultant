"""
Модуль общих зависимостей (Dependency Injection) приложения.

Предоставляет фабрики и функции-стражники для FastAPI, используемые
для проверки JWT токенов, авторизации ролей и работы со слоем данных.
"""

from typing import AsyncGenerator
from uuid import UUID
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.phase2 import User
from app.integrations.storage.factory import get_storage_client
from app.services.knowledge import KnowledgeService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Фабрика сессий базы данных."""
    async with SessionLocal() as session:
        yield session


async def get_current_user(
    db: AsyncSession = Depends(get_db), token: str = Depends(oauth2_scheme)
) -> User:
    """Извлекает и валидирует токен, возвращая объект User."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except InvalidTokenError:
        raise credentials_exception

    try:
        db_user_id = UUID(user_id)
    except ValueError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == db_user_id))
    user = result.scalars().first()
    if user is None:
        raise credentials_exception
    return user


async def get_current_customer_id(
    current_user: User = Depends(get_current_user),
) -> UUID:
    return current_user.customer_id


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Защита: только для роли admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions. Admin role required.",
        )
    return current_user


async def require_manager_or_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Защита: для ролей admin и manager."""
    if current_user.role not in ["admin", "manager"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Manager or Admin role required.",
        )
    return current_user


def get_knowledge_service(
    db: AsyncSession = Depends(get_db), storage_client=Depends(get_storage_client)
) -> KnowledgeService:
    """Фабрика для автоматической сборки и внедрения KnowledgeService."""
    return KnowledgeService(
        db_session=db,
        storage_client=storage_client,
        max_file_size=settings.KNOWLEDGE_MAX_FILE_SIZE,
        allowed_extensions=settings.KNOWLEDGE_ALLOWED_EXTENSIONS,
    )
