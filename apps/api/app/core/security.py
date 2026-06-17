"""
Модуль криптографических операций и безопасности приложения.

Обеспечивает функционал для безопасного хэширования и проверки паролей пользователей,
а также генерации зашифрованных JWT (JSON Web Tokens) access токенов.
"""

from typing import Optional
from datetime import datetime, timedelta, timezone

import jwt
import bcrypt

from app.core.config import settings


def hash_password(password: str) -> str:
    """
    Превращает чистый пароль в безопасный хэш для сохранения в БД.
    """
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Проверяет, совпадает ли введенный пользователем пароль с хэшем из БД.
    """
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Генерирует зашифрованный JWT-токен.
    Время жизни берется из аргумента или настроек, подпись идет через SECRET_KEY.
    """
    to_encode = data.copy()

    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
