"""
Схемы Pydantic для прайс-листа.
"""

from datetime import datetime
from typing import Optional
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import ProcessingStatus, TaskStage


class ProductBase(BaseModel):
    """Базовые поля товара."""

    sku: str = Field(..., max_length=100, description="Артикул товара")
    name: str = Field(..., max_length=255, description="Название товара")
    description: Optional[str] = Field(None, description="Описание товара")
    category: Optional[str] = Field(None, max_length=100, description="Категория")
    unit: Optional[str] = Field(None, max_length=50, description="Единица измерения")


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255, description="Название товара")
    description: Optional[str] = Field(None, description="Описание товара")
    category: Optional[str] = Field(None, max_length=100, description="Категория")
    unit: Optional[str] = Field(None, max_length=50, description="Единица измерения")


class ProductResponse(ProductBase):
    id: UUID
    customer_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ServiceBase(BaseModel):
    """Базовые поля услуги."""

    name: str = Field(..., max_length=255, description="Название услуги")
    description: Optional[str] = Field(None, description="Описание услуги")
    category: Optional[str] = Field(None, max_length=100, description="Категория")
    duration_minutes: Optional[int] = Field(
        None, ge=0, description="Длительность в минутах"
    )


class ServiceCreate(ServiceBase):
    pass


class ServiceUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255, description="Название услуги")
    description: Optional[str] = Field(None, description="Описание услуги")
    category: Optional[str] = Field(None, max_length=100, description="Категория")
    duration_minutes: Optional[int] = Field(
        None, ge=0, description="Длительность в минутах"
    )


class ServiceResponse(ServiceBase):
    id: UUID
    customer_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PriceItemBase(BaseModel):
    """Базовые поля ценовой позиции."""

    price: float = Field(..., ge=0, description="Цена")
    currency: str = Field(default="RUB", max_length=3, description="Валюта")


class PriceItemCreate(PriceItemBase):
    product_id: Optional[UUID] = Field(None, description="ID товара")
    service_id: Optional[UUID] = Field(None, description="ID услуги")


class PriceItemUpdate(BaseModel):
    price: Optional[float] = Field(None, ge=0, description="Цена")
    currency: Optional[str] = Field(None, max_length=3, description="Валюта")


class PriceItemResponse(PriceItemBase):
    id: UUID
    customer_id: UUID
    product_id: Optional[UUID]
    service_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PriceImportRow(BaseModel):
    """Строка импорта прайс-листа."""

    type: str = Field(..., description="Тип: product или service")
    sku: Optional[str] = Field(None, description="Артикул (для товара)")
    name: str = Field(..., description="Название")
    description: Optional[str] = Field(None, description="Описание")
    category: Optional[str] = Field(None, description="Категория")
    unit: Optional[str] = Field(None, description="Единица измерения (для товара)")
    duration_minutes: Optional[int] = Field(
        None, description="Длительность в минутах (для услуги)"
    )
    price: float = Field(..., description="Цена")
    currency: str = Field(default="RUB", description="Валюта")


class PriceImportRequest(BaseModel):
    """Запрос на импорт прайс-листа."""

    file_url: str = Field(..., description="URL файла для импорта")

    @field_validator("file_url")
    @classmethod
    def validate_file_url(cls, v: str) -> str:
        parsed = urlparse(v)
        if parsed.scheme not in ("https",):
            raise ValueError("Only HTTPS URLs are allowed for import")
        host = parsed.hostname
        if not host:
            raise ValueError("Invalid URL: no hostname")
        if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
            raise ValueError("Localhost URLs are not allowed for import")
        return v


class PriceImportResponse(BaseModel):
    """Ответ на запрос импорта."""

    task_id: str = Field(..., description="ID задачи Celery")
    status: ProcessingStatus = Field(
        default=ProcessingStatus.PENDING, description="Статус задачи"
    )


class PriceImportStatus(BaseModel):
    """Статус импорта прайс-листа."""

    task_id: str
    status: ProcessingStatus
    progress: int = 0
    stage: Optional[TaskStage] = None
    error_code: Optional[str] = None
    result: Optional[dict] = None
    error: Optional[str] = None
