"""Схемы API управления Managers и принятия приглашения."""

import re
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.capabilities import ADMIN_ROLE, MANAGER_ROLE

# Правила Telegram: 5-32 символа, латиница/цифры/подчёркивание, первый символ
# — буква. Ведущий "@" допускается при вводе, но не хранится.
_TELEGRAM_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")

PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128


def normalize_telegram_username(value: Optional[str]) -> Optional[str]:
    """Приводит введённый username к хранимому виду.

    Пустое значение означает «контакта нет» и превращается в None.
    """
    if value is None:
        return None
    normalized = value.strip().removeprefix("@")
    if not normalized:
        return None
    if not _TELEGRAM_USERNAME_RE.fullmatch(normalized):
        raise ValueError(
            "Telegram username: 5-32 символа, латиница, цифры и «_», "
            "первый символ — буква"
        )
    return normalized


def _strip_required(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Значение не может быть пустым")
    return stripped


class ManagerInviteRequest(BaseModel):
    """Данные приглашаемого Manager (также используется как first_manager
    при создании организации)."""

    full_name: str = Field(..., max_length=255, description="Имя сотрудника")
    email: EmailStr = Field(..., description="Email — логин сотрудника")
    telegram_username: Optional[str] = Field(
        default=None,
        max_length=33,
        description="Telegram username для будущей привязки (необязательно)",
    )

    @field_validator("full_name", mode="after")
    @classmethod
    def _validate_full_name(cls, value: str) -> str:
        return _strip_required(value)

    @field_validator("email", mode="after")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("telegram_username", mode="after")
    @classmethod
    def _validate_telegram_username(cls, value: Optional[str]) -> Optional[str]:
        return normalize_telegram_username(value)


class ManagerUpdateRequest(BaseModel):
    """Изменение профиля. Передаются только меняемые поля; для
    telegram_username значение null (или пустая строка) очищает контакт.
    Email и роль этим запросом не меняются."""

    # extra="forbid": попытка передать email/role/status здесь — ошибка 422,
    # а не молчаливое игнорирование поля.
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, max_length=255)
    telegram_username: Optional[str] = Field(default=None, max_length=33)

    @field_validator("full_name", mode="after")
    @classmethod
    def _validate_full_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            raise ValueError("full_name нельзя очистить")
        return _strip_required(value)

    @field_validator("telegram_username", mode="after")
    @classmethod
    def _validate_telegram_username(cls, value: Optional[str]) -> Optional[str]:
        return normalize_telegram_username(value)


class ManagerRoleUpdateRequest(BaseModel):
    role: Literal["admin", "manager"] = Field(
        ..., description=f"Новая роль: {ADMIN_ROLE} или {MANAGER_ROLE}"
    )


class ManagerResponse(BaseModel):
    """Сотрудник организации. Секреты (password_hash, токены) не отдаются."""

    id: UUID
    customer_id: UUID
    email: EmailStr
    full_name: Optional[str] = None
    role: str
    status: str = Field(..., description="invited | active | disabled")
    telegram_username: Optional[str] = None
    telegram_link_status: str = Field(..., description="unlinked | pending | linked")
    telegram_linked_at: Optional[datetime] = None
    last_login: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InviteResponse(BaseModel):
    """Выданное приглашение.

    invite_url содержит открытый токен и возвращается ТОЛЬКО в ответе на
    выдачу/повтор приглашения: в БД хранится один хэш, восстановить ссылку
    позже нельзя — нужно выдать новое приглашение.
    """

    invite_url: str
    expires_at: datetime


class ManagerInviteResponse(BaseModel):
    manager: ManagerResponse
    invite: InviteResponse


class AcceptInviteRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    password: str = Field(
        ..., min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH
    )

    @field_validator("password", mode="after")
    @classmethod
    def _password_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Пароль не может состоять из пробелов")
        return value


class AcceptInviteResponse(BaseModel):
    detail: str = "Пароль установлен. Теперь можно войти."
