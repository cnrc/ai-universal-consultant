"""
Health check endpoints для мониторинга состояния приложения.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.core.config import settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Модель ответа health check."""

    status: str = Field(..., description="Статус приложения")
    app_name: str = Field(..., description="Название приложения")
    version: str = Field(..., description="Версия приложения")
    environment: str = Field(..., description="Окружение")
    timestamp: datetime = Field(..., description="Время проверки")


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Health check",
    description="Проверка работоспособности API",
)
async def health_check() -> HealthResponse:
    """
    Базовый health check endpoint.
    
    Returns:
        HealthResponse: Информация о состоянии приложения
    """
    return HealthResponse(
        status="ok",
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
    )
