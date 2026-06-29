"""
Модуль криптографических операций и безопасности приложения.

Обеспечивает функционал для безопасного хэширования и проверки паролей пользователей,
а также генерации зашифрованных JWT (JSON Web Tokens) access токенов.
"""

from typing import Optional
from datetime import datetime, timedelta, timezone

import jwt
import secrets
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import settings

ph = PasswordHasher()


def hash_password(password: str) -> str:
    """
    Превращает чистый пароль в безопасный хэш Argon2id для сохранения в БД.
    """
    return ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Проверяет, совпадает ли введенный пользователем пароль с хэшем из БД.
    """
    try:
        ph.verify(hashed_password, plain_password)
        return True
    except VerifyMismatchError:
        return False
    except Exception:
        return False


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

def generate_widget_api_key() -> str:
    """ Генерирует безопасный случайный токен для виджета с префиксом. """
    return f"wgt_live_{secrets.token_urlsafe(32)}"


def hash_widget_api_key(api_key: str) -> str:
    """ Превращает чистый API-ключ в безопасный хэш Argon2id для сохранения в БД. """
    return ph.hash(api_key)


def verify_widget_api_key(plain_api_key: str, hashed_api_key: str) -> bool:
    """ Проверяет, совпадает ли присланный виджетом API-ключ с хэшем Argon2id из БД. """
    try:
        ph.verify(hashed_api_key, plain_api_key)
        return True
    except VerifyMismatchError:
        return False
    except Exception:
        return False