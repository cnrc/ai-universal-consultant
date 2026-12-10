"""
Схемы Pydantic для прайс-листа.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import (
    PriceImportErrorCode,
    PriceImportState,
    TaskStage,
    TaskStatus,
)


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


class PriceImportRowError(BaseModel):
    """Ошибка импорта: строка и колонка Excel, где найдена проблема."""

    row: int = Field(..., description="Номер строки в Excel (1 — заголовок)")
    column: Optional[str] = Field(None, description="Колонка шаблона")
    code: PriceImportErrorCode
    message: str


class PriceImportPreviewResponse(BaseModel):
    """Результат загрузки и проверки файла. Данные прайса ещё НЕ изменены."""

    import_id: UUID
    file_name: str
    state: PriceImportState
    total_rows: int = Field(..., description="Непустых строк данных в файле")
    new_rows: int = Field(..., description="Строки, которые создадут новые записи")
    update_rows: int = Field(..., description="Строки, которые обновят существующие")
    error_rows: int = Field(..., description="Строки с ошибками")
    errors: list[PriceImportRowError] = Field(default_factory=list)
    errors_truncated: bool = Field(
        False, description="Показана только часть ошибок (см. error_rows)"
    )
    ignored_columns: list[str] = Field(default_factory=list)
    can_confirm: bool = Field(
        ..., description="Можно подтвердить импорт (нет ошибок, preview не истёк)"
    )
    expires_at: datetime
    task_id: Optional[str] = Field(None, description="ID фоновой задачи после confirm")

    model_config = ConfigDict(from_attributes=True)


class PriceImportConfirmResponse(BaseModel):
    """Импорт подтверждён и поставлен в очередь ``imports``."""

    import_id: UUID
    task_id: str = Field(
        ..., description="ID задачи; статус: GET /prices/import/{task_id}"
    )
    status: TaskStatus = Field(default=TaskStatus.PENDING, description="Статус задачи")
    state: PriceImportState


class PriceImportStatus(BaseModel):
    """Статус импорта прайс-листа."""

    task_id: str
    status: TaskStatus
    progress: int = 0
    stage: Optional[TaskStage] = None
    error_code: Optional[str] = None
    result: Optional[dict] = None
    error: Optional[str] = None
