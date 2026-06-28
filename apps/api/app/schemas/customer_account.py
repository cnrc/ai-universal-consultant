from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CustomerAccountCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: Optional[str] = Field(default=None)
    status: str = Field(default="active", max_length=50)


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

    model_config = ConfigDict(from_attributes=True)
