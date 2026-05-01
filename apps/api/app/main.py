"""
Главный модуль FastAPI приложения.

Инициализирует приложение, настраивает middleware, регистрирует роутеры.
Точка входа для всего backend приложения.
"""
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.api import api_router
from app.core.config import settings
from app.core.logging import setup_logging

# Настраиваем логирование при импорте модуля
setup_logging()
logger = logging.getLogger(__name__)


# Lifecycle Events (startup/shutdown)

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Управление жизненным циклом приложения.
    
    Выполняется при старте и остановке приложения.
    Здесь инициализируются и закрываются подключения к БД, Redis и т.д.
    
    Args:
        app: Экземпляр FastAPI приложения
        
    Yields:
        None: Приложение работает между yield
    """
    # STARTUP
    logger.info("=" * 60)
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.info(f"Environment: {settings.ENVIRONMENT}")
    logger.info(f"Debug mode: {settings.DEBUG}")
    logger.info(f"Log level: {settings.LOG_LEVEL}")
    logger.info("=" * 60)
    
    # Здесь будет инициализация:
    # - Подключение к БД
    # - Подключение к Redis
    # - Инициализация внешних сервисов
    # - Загрузка ML моделей и т.д.
    
    logger.info("Application startup complete")
    
    yield  # Приложение работает
    
    # SHUTDOWN
    logger.info("Shutting down application...")
    
    # Здесь будет закрытие подключений:
    # - Закрытие пула БД
    # - Закрытие Redis соединений
    # - Очистка ресурсов
    
    logger.info("Application shutdown complete")


# Создание FastAPI приложения

app = FastAPI(
    **settings.fastapi_kwargs,
    lifespan=lifespan,
    description=(
        "API платформы для управления AI агентами и заказчиками. "
        "Предоставляет endpoints для работы с агентами, заказчиками, "
        "интеграциями и RAG системой."
    ),
)


# Middleware

# CORS middleware - разрешает кросс-доменные запросы
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,  # Список разрешенных origins
    allow_credentials=True,  # Разрешить отправку cookies
    allow_methods=["*"],  # Разрешить все HTTP методы
    allow_headers=["*"],  # Разрешить все заголовки
)


# Exception Handlers

@app.exception_handler(Exception)
async def global_exception_handler(request, exc: Exception):
    """
    Глобальный обработчик исключений.
    
    Ловит все необработанные исключения и возвращает единообразный ответ.
    В production скрывает детали ошибок для безопасности.
    """
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    
    # В development показываем детали ошибки
    if settings.is_development:
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error",
                "error": str(exc),
                "type": type(exc).__name__,
            }
        )
    
    # В production скрываем детали
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )


# Регистрация роутеров

# Корневой health endpoint (без префикса)
@app.get(
    "/health",
    tags=["health"],
    summary="Root health check",
    description="Базовый health check на корневом уровне для быстрой проверки",
)
async def root_health():
    """
    Корневой health endpoint.
    
    Используется для быстрой проверки доступности API
    (например, load balancer health checks).
    """
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }


# Подключаем API v1 роутеры с префиксом
app.include_router(
    api_router,
    prefix=settings.API_V1_PREFIX,
)

logger.info(f"API v1 registered at {settings.API_V1_PREFIX}")


# Точка входа для локального запуска

if __name__ == "__main__":
    """
    Запуск приложения для локальной разработки.  
    """
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,  # Автоперезагрузка при изменении кода
        log_level=settings.LOG_LEVEL.lower(),
    )