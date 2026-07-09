from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class LeadCreate(BaseModel):
    external_id: str
    platform: str
    name: Optional[str] = None


class LeadResponse(BaseModel):
    id: UUID
    customer_id: UUID
    external_id: str
    platform: str
    name: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DialogResponse(BaseModel):
    id: UUID
    customer_id: UUID
    agent_id: UUID
    lead_id: UUID
    status: str
    platform: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DialogMessageResponse(BaseModel):
    id: UUID
    customer_id: UUID
    dialog_id: UUID
    role: str
    content: str
    message_metadata: Optional[dict] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DialogDetailResponse(DialogResponse):
    messages: list[DialogMessageResponse] = []
    lead: Optional[LeadResponse] = None


class DialogListResponse(BaseModel):
    items: list[DialogResponse]
    total: int
