"""
Модуль конфигурации приложения.

Использует Pydantic Settings для загрузки и валидации конфигурации из переменных окружения.
Все настройки загружаются централизованно и доступны через глобальный объект settings.
"""

import base64
import binascii
import json
from typing import Literal

from kombu import Queue
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_ENCRYPTION_KEY_LENGTH = 32
DEFAULT_APP_ENCRYPTION_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
DEFAULT_APP_ENCRYPTION_KEYS = '{"v1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'

# Известные входные лимиты embedding-моделей (в токенах).
KNOWN_EMBEDDING_MODEL_INPUT_LIMITS: dict[str, int] = {
    "text-embedding-ada-002": 8191,
    "text-embedding-3-small": 8191,
    "text-embedding-3-large": 8191,
}


def _decode_app_encryption_key(value: str) -> bytes:
    padded_value = value.strip() + "=" * (-len(value.strip()) % 4)
    try:
        decoded = base64.b64decode(
            padded_value.encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise ValueError(
            "APP_ENCRYPTION_KEY must be a valid base64 or urlsafe-base64 string."
        ) from exc

    if len(decoded) != APP_ENCRYPTION_KEY_LENGTH:
        raise ValueError(
            "APP_ENCRYPTION_KEY must decode to exactly 32 bytes for AES-256-GCM."
        )
    return decoded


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
        description="Название приложения, отображается в документации API",
    )

    APP_VERSION: str = Field(
        default="0.1.0", description="Версия API, используется в OpenAPI документации"
    )

    ENVIRONMENT: Literal["development", "staging", "production"] = Field(
        default="development",
        description="Окружение запуска (development/staging/production)",
    )

    DEBUG: bool = Field(
        default=True, description="Режим отладки - включает подробные логи и traceback"
    )

    # API настройки

    API_V1_PREFIX: str = Field(
        default="/api/v1", description="Префикс для всех эндпоинтов API версии 1"
    )

    # CORS настройки

    CORS_ORIGINS: str = Field(
        default="http://localhost:3000,http://localhost:8000",
        description="Разрешенные origins для CORS (через запятую)",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """
        Возвращает список CORS origins.

        Парсит строку с origins разделенными запятыми в список.
        """
        return [
            origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()
        ]

    # База данных

    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/ai_agents_db",
        description="URL подключения к PostgreSQL (asyncpg драйвер для async)",
    )

    TEST_DATABASE_URL: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/ai_agents_test",
        description="URL тестовой БД для интеграционных тестов",
    )

    DB_USE_POOL: bool = Field(
        default=True,
        description=(
            "Пул соединений AsyncEngine. В Celery-воркерах должен быть выключен "
            "(false): каждая задача выполняется в собственном event loop, который "
            "закрывается по завершении, а соединение asyncpg привязано к своему loop."
        ),
    )

    # Redis

    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        description="URL подключения к Redis для кеширования и очередей",
    )

    # Celery

    CELERY_BROKER_URL: str = Field(
        default="redis://localhost:6379/0",
        description="URL брокера Celery",
    )

    CELERY_RESULT_BACKEND: str = Field(
        default="redis://localhost:6379/0",
        description="URL backend результатов Celery",
    )

    CELERY_TASK_SERIALIZER: str = Field(
        default="json",
        description="Сериализатор задач Celery",
    )

    CELERY_RESULT_SERIALIZER: str = Field(
        default="json",
        description="Сериализатор результатов Celery",
    )

    CELERY_ACCEPT_CONTENT: list[str] = Field(
        default=["json"],
        description="Допустимые форматы контента Celery",
    )

    CELERY_TASK_ACKS_LATE: bool = Field(
        default=True,
        description="Подтверждение задач после выполнения",
    )

    CELERY_TASK_REJECT_ON_WORKER_LOST: bool = Field(
        default=True,
        description="Переотправка задач при потере воркера",
    )

    CELERY_TASK_TIME_LIMIT: int = Field(
        default=600,
        description="Максимальное время выполнения задачи в секундах",
    )

    CELERY_TASK_SOFT_TIME_LIMIT: int = Field(
        default=540,
        description="Мягкий лимит времени выполнения задачи в секундах",
    )

    CELERY_TASK_TRACK_STARTED: bool = Field(
        default=True,
        description="Отслеживание статуса started для задач",
    )

    CELERY_TASK_STALE_TIMEOUT: int = Field(
        default=3600,
        description="Лимит времени для зависшей задачи",
    )

    CELERY_WORKER_PREFETCH_MULTIPLIER: int = Field(
        default=1,
        description="Количество задач, которые воркер забирает за раз",
    )

    CELERY_WORKER_CONCURRENCY: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Число процессов prefork-воркера; нужно для расчёта лимита "
            "одновременных embedding-запросов на worker"
        ),
    )

    CELERY_INCLUDE_MODULES: list[str] = Field(
        default=[
            "app.tasks.indexer",
            "app.tasks.notifications",
            "app.tasks.prices",
            "app.tasks.analytics",
            "app.tasks.retry",
            "app.tasks.cleanup",
            "app.tasks.reconcile",
            "app.tasks.outbox",
        ],
        description="Список модулей с задачами Celery для автоимпорта",
    )

    TENANT_MAX_CONCURRENT_HEAVY_TASKS: int = Field(
        default=1,
        description="Макс. одновременно запущенных тяжёлых задач на tenant.",
    )

    TENANT_SLOT_TTL_SECONDS: int = Field(
        default=1800,
        description="TTL per-tenant слота в Redis",
    )

    # Безопасность

    SECRET_KEY: str = Field(
        default="your-secret-key-change-in-production",
        description="Секретный ключ для подписи JWT токенов и других криптографических операций",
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

    APP_ENCRYPTION_KEYS: str = Field(
        default=DEFAULT_APP_ENCRYPTION_KEYS,
        description=(
            "JSON-строка со словарём ключей для AES-256-GCM. "
            'Формат: {"v1": "base64_key...", "v2": "base64_key..."}. '
        ),
    )

    @field_validator("APP_ENCRYPTION_KEYS", mode="after")
    @classmethod
    def validate_app_encryption_keys(cls, v: str, info) -> str:
        """
        Проверяет формат словаря ключей и запрещает default в production.
        """
        environment = info.data.get("ENVIRONMENT", "development")
        if environment == "production" and v == DEFAULT_APP_ENCRYPTION_KEYS:
            raise ValueError(
                "APP_ENCRYPTION_KEYS must be changed in production environment! "
                "Provide a JSON map with secure 32-byte keys encoded as base64."
            )
        try:
            keys_dict = json.loads(v)
            if not isinstance(keys_dict, dict) or not keys_dict:
                raise ValueError("Must be a non-empty JSON object")
        except json.JSONDecodeError as exc:
            raise ValueError("APP_ENCRYPTION_KEYS must be a valid JSON string") from exc

        for version, key_str in keys_dict.items():
            if not isinstance(version, str) or not isinstance(key_str, str):
                raise ValueError(  # noqa: TRY004
                    "Keys and values in JSON must be strings"
                )
            _decode_app_encryption_key(key_str)

        return v

    ACTIVE_ENCRYPTION_KEY_VERSION: str = Field(
        default="v1",
        description="Версия ключа из APP_ENCRYPTION_KEYS, которая используется для шифрования новых данных.",
    )

    @field_validator("ACTIVE_ENCRYPTION_KEY_VERSION", mode="after")
    @classmethod
    def validate_active_key_version(cls, v: str, info) -> str:
        """
        Проверяет, что активная версия существует в словаре ключей.
        """
        keys_json = info.data.get("APP_ENCRYPTION_KEYS", DEFAULT_APP_ENCRYPTION_KEYS)
        try:
            keys_dict = json.loads(keys_json)
        except (json.JSONDecodeError, TypeError):
            return v

        if v not in keys_dict:
            raise ValueError(
                f"Active key version '{v}' not found in APP_ENCRYPTION_KEYS"
            )
        return v

    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=30, description="Время жизни JWT access токена в минутах"
    )

    ALGORITHM: str = Field(
        default="HS256", description="Алгоритм шифрования JWT токенов"
    )

    INVITE_TOKEN_TTL_HOURS: int = Field(
        default=72,
        ge=1,
        description="Время жизни одноразового invite-токена менеджера в часах",
    )

    # Отдельного поля под адрес админки не заводим: BASE_URL уже есть в
    # проекте и на него же указывают NEXT_PUBLIC_BASE_URL, CORS_ORIGINS и
    # TELEGRAM_WEBHOOK_BASE_URL — админка обслуживается на нём же
    # (см. ADMIN_PATH=/ в .env.example). Ссылка-приглашение строится из
    # этого поля.
    BASE_URL: str = Field(
        default="http://localhost:3000",
        description="Публичный адрес приложения (без завершающего /).",
    )

    # Объектное хранилище (S3-совместимое)

    STORAGE_ENDPOINT: str = Field(
        default="http://localhost:9000",
        description="URL S3-совместимого API хранилища",
    )

    STORAGE_ACCESS_KEY: str = Field(
        default="rustfsadmin",
        description="Access key для object storage",
    )

    STORAGE_SECRET_KEY: str = Field(
        default="rustfsadmin",
        description="Secret key для object storage",
    )

    STORAGE_BUCKET: str = Field(
        default="ai-platform",
        description="Имя bucket для файлов тенантов",
    )

    STORAGE_REGION: str = Field(
        default="us-east-1",
        description="Регион AWS, требуемый клиентом boto3 S3",
    )

    STORAGE_USE_SSL: bool = Field(
        default=False,
        description="Использовать HTTPS при подключении к хранилищу",
    )

    STORAGE_FORCE_PATH_STYLE: bool = Field(
        default=True,
        description="Path-style addressing (обязательно для S3-совместимых хранилищ)",
    )

    KNOWLEDGE_MAX_FILE_SIZE: int = Field(
        default=10 * 1024 * 1024,
        description="Максимальный размер файла для базы знаний в байтах (по умолчанию 10 МБ)",
    )

    KNOWLEDGE_ALLOWED_EXTENSIONS: set[str] = Field(
        default={".txt", ".pdf", ".docx"},
        description="Список разрешенных расширений файлов для базы знаний (в нижнем регистре)",
    )

    KNOWLEDGE_CHUNK_SIZE: int = Field(
        default=400,
        gt=0,
        description="Максимальный размер чанка в токенах",
    )

    KNOWLEDGE_CHUNK_OVERLAP: int = Field(
        default=40,
        ge=0,
        description="Перекрытие между соседними чанками в токенах",
    )

    EMBEDDING_MAX_INPUT_TOKENS: int = Field(
        default=8191,
        gt=0,
        description="Максимальный лимит токенов на один вход embedding-модели",
    )

    PRICING_IMPORT_MAX_FILE_SIZE: int = Field(
        default=50 * 1024 * 1024,
        description="Максимальный размер импортируемого файла прайс-листа в байтах (по умолчанию 50 МБ)",
    )

    PRICING_IMPORT_ALLOWED_HOSTS: str = Field(
        default="",
        description=(
            "Разрешённые хосты для импорта прайс-листа (через запятую). "
            "Обязательный параметр: если пусто — импорт заблокирован."
        ),
    )

    TELEGRAM_WEBHOOK_BASE_URL: str = Field(
        default="", description="Базовый URL для установки webhook."
    )
    TELEGRAM_PROCESSED_UPDATE_TTL_DAYS: int = Field(
        default=30, description="Дней хранить записи telegram_processed_update."
    )
    TELEGRAM_WEBHOOK_BODY_MAX_BYTES: int = Field(
        default=128 * 1024,
        ge=1024,
        description="Максимальный размер тела входящего Telegram webhook (байт).",
    )
    TELEGRAM_WEBHOOK_IP_RATE_LIMIT_PER_MINUTE: int = Field(
        default=300,
        ge=1,
        description="Лимит запросов webhook с одного IP в минуту (приложение).",
    )
    TELEGRAM_USER_MESSAGES_PER_MINUTE: int = Field(
        default=20,
        ge=1,
        description="Лимит сообщений одного Telegram-пользователя боту в минуту.",
    )

    SUPPORTED_LLM_PROVIDERS: str = Field(
        default="",
        description=(
            "Comma-separated список provider_type, которые нужно показывать "
            "в UI при создании LLM-конфигурации (например: 'timeweb,openai'). "
            "Пусто = показывать все реально реализованные адаптеры. "
            "ВАЖНО: это только фильтр отображения — не может разрешить тип, "
            "для которого нет реализованного адаптера (см. "
            "app.integrations.llm.get_supported_provider_types)."
        ),
    )

    # Embeddings

    EMBEDDING_PROVIDER: str = Field(
        default="hash",
        description="Провайдер эмбеддингов: hash (для dev), openai, и т.д.",
    )

    EMBEDDING_MODEL: str = Field(
        default="text-embedding-ada-002",
        description="Модель эмбеддингов",
    )

    EMBEDDING_TOKENIZER_ENCODING: str | None = Field(
        default=None,
        description=(
            "Явное имя tiktoken-кодировки для моделей, которых нет в маппинге "
            "tiktoken (например, cl100k_base). Если не задано и модель "
            "неизвестна, используется консервативный fallback по UTF-8 байтам."
        ),
    )

    EMBEDDING_API_URL: str | None = Field(
        default=None,
        description="URL API для эмбеддингов (если отличается от стандартного)",
    )

    EMBEDDING_API_KEY: str | None = Field(
        default=None,
        description="API-ключ для сервиса эмбеддингов",
    )

    EMBEDDING_MAX_CONCURRENCY: int = Field(
        default=5,
        gt=0,
        description="Максимум одновременных запросов к embedding API",
    )

    EMBEDDING_BATCH_SIZE: int = Field(
        default=20,
        gt=0,
        le=2048,
        description="Максимальный размер батча у эмбеддинга",
    )

    EMBEDDING_BATCH_MAX_CHARS: int | None = Field(
        default=10_000_000,
        description="Максимальная сумма символов в одном provider-batch (опционально)",
    )

    EMBEDDING_BATCH_MAX_TOKENS: int | None = Field(
        default=None,
        description="Максимальная оценка токенов в одном provider-batch (опционально)",
    )

    EMBEDDING_CONCURRENCY_PER_WORKER: int | None = Field(
        default=None,
        description=(
            "Явный лимит одновременных batch-запросов на один "
            "worker-процесс; по умолчанию EMBEDDING_MAX_CONCURRENCY "
            "делится на CELERY_WORKER_CONCURRENCY"
        ),
    )

    EMBEDDING_RETRY_BACKOFF_BASE: float = Field(
        default=0.5,
        gt=0,
        description="Пауза между retry для эмбеддингов (секунды)",
    )

    EMBEDDING_DIMENSIONS: int = Field(
        default=1536,
        gt=0,
        description="Размерность вектора эмбеддинга",
    )

    EMBEDDING_VERSION: str = Field(
        default="v1",
        description="Версия embedding-алгоритма/формата",
    )

    CHUNKING_VERSION: str = Field(
        default="v3",
        description="Версия алгоритма чанкинга",
    )

    @model_validator(mode="after")
    def validate_chunking_settings(self) -> "Settings":
        if self.KNOWLEDGE_CHUNK_OVERLAP >= self.KNOWLEDGE_CHUNK_SIZE:
            raise ValueError(
                "KNOWLEDGE_CHUNK_OVERLAP must be less than KNOWLEDGE_CHUNK_SIZE"
            )
        limit = self.embedding_input_token_limit()
        if self.KNOWLEDGE_CHUNK_SIZE > limit:
            raise ValueError(
                "KNOWLEDGE_CHUNK_SIZE must not exceed the embedding model "
                f"input limit ({limit} tokens)"
            )
        return self

    def embedding_input_token_limit(self) -> int:
        """Эффективный лимит входа embedding-модели в токенах."""
        known = KNOWN_EMBEDDING_MODEL_INPUT_LIMITS.get(self.EMBEDDING_MODEL)
        if known is not None:
            return min(self.EMBEDDING_MAX_INPUT_TOKENS, known)
        return self.EMBEDDING_MAX_INPUT_TOKENS

    EMBEDDING_REQUEST_TIMEOUT_SECONDS: float | None = Field(
        default=None,
        description="Общий таймаут запроса на provider-batch (секунды)",
    )

    @field_validator("EMBEDDING_PROVIDER", mode="after")
    @classmethod
    def validate_embedding_provider(cls, v: str, info) -> str:
        environment = info.data.get("ENVIRONMENT", "development")
        if environment == "production" and v == "hash":
            raise ValueError(
                "EMBEDDING_PROVIDER='hash' is not allowed in production. "
                "Use a real embedding provider (e.g., openai)."
            )
        return v

    # Timeout, Retry

    LLM_TIMEOUT_CONNECT: float = Field(
        default=5.0,
        description="Таймаут на установку TCP-соединения с LLM API (секунды)",
    )

    LLM_TIMEOUT_READ: float = Field(
        default=30.0,
        description="Таймаут на ожидание ответа от LLM API (секунды)",
    )

    LLM_TIMEOUT_WRITE: float = Field(
        default=10.0,
        description="Таймаут на отправку тела запроса к LLM API (секунды)",
    )

    LLM_TIMEOUT_POOL: float = Field(
        default=10.0,
        description="Таймаут на получение соединения из пула для LLM (секунды)",
    )

    LLM_MAX_RETRIES: int = Field(
        default=2,
        description="Максимум повторных попыток для LLM",
    )

    LLM_RETRY_BACKOFF_BASE: float = Field(
        default=0.5,
        description="Пауза между retry (секунды).",
    )

    EMBEDDING_TIMEOUT_CONNECT: float = Field(
        default=5.0,
        description="Таймаут на подключение к Embedding API (секунды)",
    )

    EMBEDDING_TIMEOUT_READ: float = Field(
        default=15.0,
        description="Таймаут на ответ от Embedding API (секунды)",
    )

    EMBEDDING_TIMEOUT_WRITE: float = Field(
        default=10.0,
        description="Таймаут на отправку тела запроса к Embedding API (секунды)",
    )

    EMBEDDING_TIMEOUT_POOL: float = Field(
        default=10.0,
        description="Таймаут на получение соединения из пула для Embedding (секунды)",
    )

    EMBEDDING_MAX_RETRIES: int = Field(
        default=2,
        description="Максимум повторных попыток для Embedding",
    )

    INTERACTIVE_REQUEST_BUDGET: float = Field(
        default=45.0,
        description="Общий бюджет на интерактивный запрос (секунды)",
    )

    BACKGROUND_REQUEST_BUDGET: float = Field(
        default=300.0,
        description="Бюджет для фоновых задач Celery (секунды)",
    )

    HTTP_POOL_MAX_CONNECTIONS: int = Field(
        default=20,
        description="Максимум TCP-соединений в пуле (для всех внешних API)",
    )

    HTTP_POOL_MAX_KEEPALIVE: int = Field(
        default=5,
        description="Сколько соединений держать открытыми между запросами",
    )

    MIN_RETRY_BUDGET_SECONDS: float = Field(
        default=2.0,
        description="Минимальный остаток бюджета для запуска retry (секунды)",
    )

    # RAG

    RAG_TOP_K: int = Field(
        default=5,
        description="Количество результатов по умолчанию для семантического поиска (top-k)",
    )

    # Логирование

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", description="Уровень логирования приложения"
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
    def storage_enabled(self) -> bool:
        """Проверка, что настройки object storage заполнены."""
        return bool(
            self.STORAGE_ENDPOINT
            and self.STORAGE_ACCESS_KEY
            and self.STORAGE_SECRET_KEY
            and self.STORAGE_BUCKET
        )

    @property
    def encryption_keys_bytes(self) -> dict[str, bytes]:
        """Словарь декодированных ключей для AES-256-GCM."""
        keys_dict = json.loads(self.APP_ENCRYPTION_KEYS)
        return {
            version: _decode_app_encryption_key(key_str)
            for version, key_str in keys_dict.items()
        }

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
            kwargs.update(
                {
                    "docs_url": None,
                    "redoc_url": None,
                    "openapi_url": None,
                }
            )

        return kwargs

    @property
    def celery_config(self) -> dict:
        config = {
            "broker_url": self.CELERY_BROKER_URL,
            "result_backend": self.CELERY_RESULT_BACKEND,
            "task_serializer": self.CELERY_TASK_SERIALIZER,
            "result_serializer": self.CELERY_RESULT_SERIALIZER,
            "accept_content": self.CELERY_ACCEPT_CONTENT,
            "task_acks_late": self.CELERY_TASK_ACKS_LATE,
            "task_reject_on_worker_lost": self.CELERY_TASK_REJECT_ON_WORKER_LOST,
            "task_time_limit": self.CELERY_TASK_TIME_LIMIT,
            "task_soft_time_limit": self.CELERY_TASK_SOFT_TIME_LIMIT,
            "task_track_started": self.CELERY_TASK_TRACK_STARTED,
            "worker_prefetch_multiplier": self.CELERY_WORKER_PREFETCH_MULTIPLIER,
            "include": self.CELERY_INCLUDE_MODULES,
            "task_default_queue": "default",
            "task_queues": (
                Queue("default", routing_key="default"),
                Queue("documents", routing_key="documents"),
                Queue("embeddings", routing_key="embeddings"),
                Queue("imports", routing_key="imports"),
                Queue("notifications", routing_key="notifications"),
            ),
            "beat_schedule": {
                "cleanup_telegram_processed_updates": {
                    "task": "tasks.cleanup_telegram_processed_updates",
                    "schedule": 86400,
                },
                "retry_telegram_webhook_removals": {
                    "task": "tasks.retry_telegram_webhook_removals",
                    "schedule": 60,
                },
                "reconcile_stale_background_tasks": {
                    "task": "tasks.reconcile_stale_background_tasks",
                    "schedule": 300,
                },
                "dispatch_pipeline_outbox": {
                    "task": "tasks.dispatch_pipeline_outbox",
                    "schedule": 10,
                },
            },
            "task_routes": {
                "tasks.parse_document": {"queue": "documents"},
                "tasks.chunk_document": {"queue": "documents"},
                "tasks.embed_document": {"queue": "embeddings"},
                "tasks.index_document": {"queue": "documents"},
                "app.tasks.prices.import_pricelist": {"queue": "imports"},
                "send_escalation_notification": {"queue": "notifications"},
                "send_order_notification": {"queue": "notifications"},
                "tasks.health_check": {"queue": "default"},
                "tasks.cleanup_telegram_processed_updates": {"queue": "default"},
                "tasks.retry_telegram_webhook_removals": {"queue": "default"},
                "tasks.dispatch_pipeline_outbox": {"queue": "default"},
            },
        }
        if self.CELERY_WORKER_CONCURRENCY:
            config["worker_concurrency"] = self.CELERY_WORKER_CONCURRENCY
        return config


# Глобальный объект настроек

# Создаем единственный экземпляр настроек при импорте модуля
# Все модули приложения должны импортировать этот объект
settings = Settings()
