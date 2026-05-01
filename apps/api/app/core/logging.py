"""
Модуль настройки логирования приложения.

Настраивает структурированное логирование для всего приложения.
"""
import logging
import sys
from typing import Any

from app.core.config import settings


def setup_logging() -> None:
    """
    Настраивает логирование для приложения.
    
    Конфигурирует:
    - Уровень логирования из настроек
    - Формат вывода логов
    - Обработчики (console)
    """
    # Получаем корневой логгер
    root_logger = logging.getLogger()
    
    # Устанавливаем уровень логирования из конфигурации
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    root_logger.setLevel(log_level)
    
    # Удаляем существующие обработчики
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # Создаем обработчик для вывода в консоль
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    
    # Настраиваем формат логов
    if settings.is_development:
        # В development - подробный формат с цветами
        formatter = ColoredFormatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
    else:
        # В production - структурированный формат (JSON-like)
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
    
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
    
    # Настраиваем уровни для сторонних библиотек
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("fastapi").setLevel(logging.INFO)


class ColoredFormatter(logging.Formatter):
    """
    Форматтер с цветным выводом для консоли.
    
    Добавляет цвета к уровням логирования для лучшей читаемости в development.
    """
    
    # ANSI escape коды для цветов
    COLORS = {
        "DEBUG": "\033[36m",      # Cyan
        "INFO": "\033[32m",       # Green
        "WARNING": "\033[33m",    # Yellow
        "ERROR": "\033[31m",      # Red
        "CRITICAL": "\033[35m",   # Magenta
    }
    RESET = "\033[0m"
    
    def format(self, record: logging.LogRecord) -> str:
        """
        Форматирует запись лога с добавлением цвета.
        
        Args:
            record: Запись лога
            
        Returns:
            Отформатированная строка с цветами
        """
        # Сохраняем оригинальный levelname
        original_levelname = record.levelname
        
        # Добавляем цвет к levelname
        if record.levelname in self.COLORS:
            record.levelname = (
                f"{self.COLORS[record.levelname]}"
                f"{record.levelname}"
                f"{self.RESET}"
            )
        
        # Форматируем запись
        result = super().format(record)
        
        # Восстанавливаем оригинальный levelname
        record.levelname = original_levelname
        
        return result
