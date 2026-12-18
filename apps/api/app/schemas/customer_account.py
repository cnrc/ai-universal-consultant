from datetime import datetime
from typing import Optional, List
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.manager import InviteResponse, ManagerInviteRequest, ManagerResponse


class CustomerAccountCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: Optional[str] = Field(default=None)
    status: str = Field(default="active", max_length=50)


class CustomerAccountCreateWithManager(CustomerAccountCreate):
    """Создание организации вместе с первым Manager (одна транзакция)."""

    first_manager: ManagerInviteRequest = Field(
        ..., description="Первый Manager организации (получит invite)"
    )


class CustomerAccountUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None)
    status: Optional[str] = Field(default=None, max_length=50)


class CustomerAccountResponse(BaseModel):
    id: UUID
    name: str
    description: Optional[str] = None
    status: str
    created_at: datetime
    allowed_import_urls: Optional[List[str]] = Field(
        default_factory=list, description="Список разрешенных URL для импорта"
    )
    agents_count: Optional[int] = Field(
        default=None,
        description="Число агентов организации (заполняется в списке организаций)",
    )

    model_config = ConfigDict(from_attributes=True)


class CustomerAccountWithManagerResponse(CustomerAccountResponse):
    """Ответ на создание организации: сама организация, её первый Manager
    и одноразовое приглашение (ссылка показывается только здесь)."""

    first_manager: ManagerResponse
    invite: InviteResponse


class AllowedImportUrlCreate(BaseModel):
    """Схема для добавления нового URL"""

    url: str = Field(..., description="URL для добавления в белый список")

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v.rstrip("/")


class AllowedImportUrlDelete(BaseModel):
    """Схема для удаления URL"""

    url: str = Field(..., description="URL для удаления из белого списка")

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v.rstrip("/")
