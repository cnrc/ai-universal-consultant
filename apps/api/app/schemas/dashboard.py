from typing import Optional

from pydantic import BaseModel, Field


class DashboardSummaryResponse(BaseModel):
    """Агрегированные счётчики для Dashboard.

    None означает, что у роли нет capability на соответствующий ресурс;
    frontend в этом случае не показывает показатель.
    """

    total_agents: Optional[int] = Field(default=None)
    active_agents: Optional[int] = Field(default=None)
    documents: Optional[int] = Field(default=None)
    pricing_items: Optional[int] = Field(default=None)
    api_keys: Optional[int] = Field(default=None)
    total_chats: Optional[int] = Field(default=None)
    active_chats: Optional[int] = Field(default=None)
    escalation_chats: Optional[int] = Field(default=None)
    total_orders: Optional[int] = Field(default=None)
