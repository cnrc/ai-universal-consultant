from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PromptTemplateCreate(BaseModel):
    name: str = Field(..., max_length=255)
    template_text: str


class PromptTemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    template_text: Optional[str] = Field(default=None)


class PromptTemplateResponse(BaseModel):
    id: UUID
    customer_id: UUID
    name: str
    template_text: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
