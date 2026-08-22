from datetime import datetime
from typing import Optional
from uuid import UUID

from app.core.enums import ProcessingStatus, TaskStage, TaskType
from app.db.base import BaseModel


class TaskStatusResponse(BaseModel):
    task_id: str
    type: TaskType
    customer_id: UUID
    resource_id: Optional[str] = None
    stage: Optional[TaskStage] = None
    status: ProcessingStatus
    progress: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
