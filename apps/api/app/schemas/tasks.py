from datetime import datetime
from typing import Optional
from uuid import UUID

from app.core.enums import TaskStatus, TaskStage, TaskType
from pydantic import BaseModel


class TaskStatusResponse(BaseModel):
    task_id: str
    type: TaskType
    customer_id: UUID
    resource_id: Optional[str] = None
    stage: Optional[TaskStage] = None
    status: TaskStatus
    progress: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
