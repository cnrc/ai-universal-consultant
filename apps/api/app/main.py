"""
Главный модуль FastAPI приложения.

Инициализирует приложение, настраивает middleware, регистрирует роутеры.
Точка входа для всего backend приложения.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.api import api_router
from app.core.config import settings
from app.core.logging import setup_logging, get_logger

# Настраиваем логирование при импорте модуля
setup_logging()
logger = get_logger(__name__)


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
    logger.info(
        "starting_application", app_name=settings.APP_NAME, version=settings.APP_VERSION
    )
    logger.info(
        "environment_config",
        environment=settings.ENVIRONMENT,
        debug=settings.DEBUG,
        log_level=settings.LOG_LEVEL,
    )
    logger.info("=" * 60)

    # Подключение к БД — проверка соединения (SELECT 1)
    from app.db import engine
    from sqlalchemy import text

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("db_connected")
    except Exception as exc:
        logger.error("db_connection_failed", error=str(exc), exc_info=True)
        raise

    # Объектное хранилище — создание bucket при отсутствии
    from fastapi.concurrency import run_in_threadpool

    from app.integrations.storage.factory import get_storage_client

    try:
        storage = get_storage_client()
        await run_in_threadpool(storage.ensure_bucket)
        logger.info("storage_bucket_ready", bucket=storage.bucket)
    except Exception as exc:
        logger.warning("storage_bucket_warning", error=str(exc))

    logger.info("application_startup_complete")

    yield  # Приложение работает

    # SHUTDOWN
    logger.info("shutting_down_application")

    # Закрытие пула БД
    await engine.dispose()
    logger.info("db_disconnected")

    logger.info("application_shutdown_complete")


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
    logger.error(
        "unhandled_exception",
        exception=str(exc),
        exception_type=type(exc).__name__,
        exc_info=True,
    )

    # В development показываем детали ошибки
    if settings.is_development:
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error",
                "error": str(exc),
                "type": type(exc).__name__,
            },
        )

    # В production скрываем детали
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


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

logger.info("api_v1_registered", prefix=settings.API_V1_PREFIX)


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
