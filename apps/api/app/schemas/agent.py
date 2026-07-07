from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentCreate(BaseModel):
    name: str = Field(..., max_length=255)
    is_active: bool = Field(default=True)
    tone_of_voice: Optional[str] = Field(default=None, max_length=100)
    provider_config_id: Optional[UUID] = Field(default=None)
    prompt_template_id: Optional[UUID] = Field(default=None)


class AgentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    is_active: Optional[bool] = Field(default=None)
    tone_of_voice: Optional[str] = Field(default=None, max_length=100)
    provider_config_id: Optional[UUID] = Field(default=None)
    prompt_template_id: Optional[UUID] = Field(default=None)


class AgentResponse(BaseModel):
    id: UUID
    customer_id: UUID
    name: str
    is_active: bool
    tone_of_voice: Optional[str] = None
    provider_config_id: Optional[UUID] = None
    prompt_template_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AgentReplyRequest(BaseModel):
    message: str
    dialog_history: list[dict] = Field(default_factory=list)


class DialogMessage(BaseModel):
    role: str = Field(pattern=r"^(system|user|assistant)$")
    content: str = Field(max_length=4096)

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        allowed = {"system", "user", "assistant"}
        if v not in allowed:
            raise ValueError(f"role must be one of {allowed}")
        return v


class AgentReplyResponse(BaseModel):
    answer: str
    used_chunks: list[dict] = Field(default_factory=list)
    confidence: float = Field(default=0.5)
    intent: str = ""
    need_escalation: bool = False
    suggested_order_items: list[dict] = Field(default_factory=list)

    @field_validator("confidence", mode="before")
    @classmethod
    def clamp_confidence(cls, v: object) -> float:
        try:
            val = float(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 0.5
        return max(0.0, min(1.0, val))
