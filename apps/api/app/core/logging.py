"""
Модуль настройки структурированного логирования приложения.

Использует structlog для структурированных JSON-логов в production
и читаемых цветных логов в development.
"""

import logging
import sys
from typing import cast

import structlog
from structlog.typing import Processor

from app.core.config import settings


def setup_logging() -> None:
    """
    Настраивает структурированное логирование для приложения.

    Конфигурирует:
    - structlog с JSON-форматом для production
    - Цветной консольный вывод для development
    - Уровень логирования из настроек
    - Интеграцию со стандартным logging
    """
    # Устанавливаем уровень логирования
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    # Настраиваем уровни для сторонних библиотек
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("fastapi").setLevel(logging.INFO)
    # httpx/httpcore на уровне INFO пишут URL запроса целиком. URL Telegram Bot
    # API содержит Bot Token (/bot<TOKEN>/...), поэтому их INFO-логи отключаем.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    # Общие процессоры для всех окружений
    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if settings.is_development:
        # Development: цветной консольный вывод с читаемым форматом
        processors: list[Processor] = shared_processors + [
            structlog.processors.ExceptionRenderer(),
            structlog.dev.ConsoleRenderer(
                colors=True,
                exception_formatter=structlog.dev.plain_traceback,
            ),
        ]
    else:
        # Production/Staging: JSON-логи для парсинга системами мониторинга
        processors = shared_processors + [
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer(),
        ]

    # Конфигурируем structlog
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """
    Получить структурированный логгер.

    Args:
        name: Имя логгера (обычно __name__ модуля)

    Returns:
        Настроенный structlog логгер

    Example:
        >>> logger = get_logger(__name__)
        >>> logger.info("user_login", user_id=123, ip="192.168.1.1")
    """
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))
