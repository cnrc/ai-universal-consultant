from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LlmProviderConfigCreate(BaseModel):
    provider_type: str = Field(..., max_length=50)
    model_name: str = Field(..., max_length=100)
    api_key_plaintext: str = Field(
        ..., description="API-ключ LLM (будет зашифрован при хранении)"
    )
    settings: Optional[dict] = Field(default=None)


class LlmProviderConfigUpdate(BaseModel):
    provider_type: Optional[str] = Field(default=None, max_length=50)
    model_name: Optional[str] = Field(default=None, max_length=100)
    api_key_plaintext: Optional[str] = Field(
        default=None, description="Новый API-ключ (будет зашифрован)"
    )
    settings: Optional[dict] = Field(default=None)


class LlmProviderConfigResponse(BaseModel):
    id: UUID
    customer_id: UUID
    provider_type: str
    model_name: str
    settings: Optional[dict] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SupportedProviderType(BaseModel):
    """Элемент реестра поддерживаемых LLM-адаптеров (для форм создания на фронте)."""

    value: str = Field(..., description="provider_type, значение для сохранения")
    label: str = Field(..., description="Человекочитаемое название для UI")
