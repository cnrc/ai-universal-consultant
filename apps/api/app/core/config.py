"""
Модуль конфигурации приложения.

Использует Pydantic Settings для загрузки и валидации конфигурации из переменных окружения.
Все настройки загружаются централизованно и доступны через глобальный объект settings.
"""
from typing import Literal
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Класс настроек приложения.
    
    Автоматически загружает значения из:
    1. Переменных окружения
    2. Файла .env (если существует)
    3. Значений по умолчанию (если указаны)
    
    Pydantic автоматически валидирует типы и значения при загрузке.
    """
    
    # Основные настройки приложения
    
    APP_NAME: str = Field(
        default="AI Agents Platform API",
        description="Название приложения, отображается в документации API"
    )
    
    APP_VERSION: str = Field(
        default="0.1.0",
        description="Версия API, используется в OpenAPI документации"
    )
    
    ENVIRONMENT: Literal["development", "staging", "production"] = Field(
        default="development",
        description="Окружение запуска (development/staging/production)"
    )
    
    DEBUG: bool = Field(
        default=True,
        description="Режим отладки - включает подробные логи и traceback"
    )
    
    # API настройки
    
    API_V1_PREFIX: str = Field(
        default="/api/v1",
        description="Префикс для всех эндпоинтов API версии 1"
    )
    
    # CORS настройки
    
    CORS_ORIGINS: str = Field(
        default="http://localhost:3000,http://localhost:8000",
        description="Разрешенные origins для CORS (через запятую)"
    )
    
    @property
    def cors_origins_list(self) -> list[str]:
        """
        Возвращает список CORS origins.
        
        Парсит строку с origins разделенными запятыми в список.
        """
        if isinstance(self.CORS_ORIGINS, str):
            return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        return self.CORS_ORIGINS
    
    # База данных
    
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/ai_agents_db",
        description="URL подключения к PostgreSQL (asyncpg драйвер для async)"
    )
    
    # Redis
    
    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        description="URL подключения к Redis для кеширования и очередей"
    )
    
    # Безопасность
    
    SECRET_KEY: str = Field(
        default="your-secret-key-change-in-production",
        description="Секретный ключ для подписи JWT токенов и других криптографических операций"
    )
    
    @field_validator("SECRET_KEY", mode="after")
    @classmethod
    def validate_secret_key(cls, v: str, info) -> str:
        """
        Проверяет, что SECRET_KEY изменен в production окружении.
        """
        environment = info.data.get("ENVIRONMENT", "development")
        if environment == "production" and v == "your-secret-key-change-in-production":
            raise ValueError(
                "SECRET_KEY must be changed in production environment! "
                "Generate a secure random key."
            )
        return v
    
    # Логирование
    
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Уровень логирования приложения"
    )
    
    # Конфигурация Pydantic Settings
    
    model_config = SettingsConfigDict(
        # Имя файла .env для загрузки переменных
        env_file=".env",
        # Кодировка файла .env
        env_file_encoding="utf-8",
        # Игнорировать лишние поля в .env
        extra="ignore",
        # Чувствительность к регистру переменных окружения
        case_sensitive=True,
    )
    
    # Вычисляемые свойства
    
    @property
    def is_development(self) -> bool:
        """Проверка, что приложение запущено в режиме разработки."""
        return self.ENVIRONMENT == "development"
    
    @property
    def is_production(self) -> bool:
        """Проверка, что приложение запущено в production."""
        return self.ENVIRONMENT == "production"
    
    @property
    def fastapi_kwargs(self) -> dict:
        """
        Возвращает словарь параметров для инициализации FastAPI приложения.
        
        В production отключается автоматическая документация для безопасности.
        """
        kwargs = {
            "title": self.APP_NAME,
            "version": self.APP_VERSION,
            "debug": self.DEBUG,
        }
        
        # В production отключаем автодокументацию
        if self.is_production:
            kwargs.update({
                "docs_url": None,
                "redoc_url": None,
                "openapi_url": None,
            })
        
        return kwargs



# Глобальный объект настроек

# Создаем единственный экземпляр настроек при импорте модуля
# Все модули приложения должны импортировать этот объект
settings = Settings()
