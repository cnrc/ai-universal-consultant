# Backend Bootstrap Guide

Запуск backend приложения на FastAPI для локальной разработки.

## Предварительные требования

### Системные требования

- **Python 3.12+** - основной язык разработки
- **pip** - менеджер пакетов Python
- **Git** - система контроля версий

### Опционально (для полной функциональности)

- **PostgreSQL 15+** - основная база данных
- **Redis 7+** - кеширование и очереди задач
- **Docker** - для запуска зависимостей в контейнерах

## Запуск

### 1. Клонирование репозитория

```bash
git clone <repository-url>
cd ai-universal-consultant
```

### 2. Создание виртуального окружения

#### Windows (PowerShell/CMD)

```bash
# Создание venv
python -m venv venv

# Активация (PowerShell)
.\venv\Scripts\activate

# Активация (CMD)
venv\Scripts\activate.bat

# Активация (Git Bash)
source venv/Scripts/activate
```

#### Linux/macOS

```bash
# Создание venv
python3 -m venv venv

# Активация
source venv/bin/activate
```

### 3. Установка зависимостей

#### Для production

```bash
cd apps/api
pip install -r requirements.txt
```

#### Для разработки

```bash
cd apps/api
pip install -r requirements-dev.txt
```

### 4. Настройка переменных окружения

Создайте файл `.env` на основе `.env.example`:

```bash
cp .env.example .env
```

Минимальная конфигурация для запуска (без БД):

```env
# Основные настройки
APP_NAME="AI Agents Platform API"
APP_VERSION="0.1.0"
ENVIRONMENT="development"
DEBUG=true

# API настройки
API_V1_PREFIX="/api/v1"

# CORS настройки
CORS_ORIGINS="http://localhost:3000,http://localhost:8000"

# Логирование
LOG_LEVEL="INFO"
```

### 5. Запуск приложения

#### Через Python напрямую

```bash
cd apps/api
python -m app.main
```

#### Через Uvicorn

```bash
cd apps/api
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

#### Через Makefile

```bash
cd apps/api
make run
```

### 6. Тесты

#### Тесты с подробным выводом

```bash
cd apps/api
make test
```

#### Тесты с измерением покрытия

```bash
cd apps/api
make test-cov
```

### 7. Проверка работоспособности

После запуска приложение будет доступно по адресу: `http://localhost:8000`

#### Проверка health endpoints

**Корневой health check:** http://localhost:8000/health

Ожидаемый ответ:
```json
{
  "status": "ok",
  "app": "AI Agents Platform API",
  "version": "0.1.0"
}
```

**API v1 health check:** http://localhost:8000/api/v1/health

Ожидаемый ответ:
```json
{
  "status": "ok",
  "app_name": "AI Agents Platform API",
  "version": "0.1.0",
  "environment": "development",
  "timestamp": "2026-05-01T12:00:00.000Z"
}
```

### 7. Доступ к документации API

FastAPI автоматически генерирует интерактивную документацию:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI Schema**: http://localhost:8000/openapi.json

> **Примечание**: В production окружении документация отключается автоматически для безопасности.

## Структура проекта

```
apps/api/
├── app/                          # Основной код приложения
│   ├── main.py                   # Точка входа FastAPI
│   ├── api/                      # API endpoints
│   │   └── v1/                   # API версии 1
│   │       ├── api.py            # Главный роутер v1
│   │       └── routers/          # Роутеры по модулям
│   │           └── health.py     # Health check endpoints
│   ├── core/                     # Ядро приложения
│   │   ├── config.py             # Конфигурация (Pydantic Settings)
│   │   ├── logging.py            # Настройка логирования
│   │   └── security.py           # Безопасность (JWT, хеширование)
│   ├── db/                       # База данных
│   │   ├── base.py               # Базовые классы
│   │   └── session.py            # Управление сессиями
│   ├── models/                   # SQLAlchemy модели
│   ├── schemas/                  # Pydantic схемы
│   ├── repositories/             # Репозитории (Data Access Layer)
│   ├── services/                 # Бизнес-логика
│   ├── integrations/             # Внешние интеграции
│   │   ├── llm/                  # LLM провайдеры
│   │   ├── storage/              # Хранилище файлов
│   │   └── telegram/             # Telegram бот
│   ├── rag/                      # RAG система
│   ├── tasks/                    # Celery задачи
│   └── utils/                    # Утилиты
├── alembic/                      # Миграции БД
├── tests/                        # Тесты
├── .env.example                  # Пример конфигурации
├── requirements.txt              # Зависимости
└── Makefile                      # Команды для разработки
```


## Разработка

### Горячая перезагрузка

При запуске с флагом `--reload` Uvicorn автоматически перезагружает приложение при изменении кода:

```bash
uvicorn app.main:app --reload
```

### Логирование

Логи настраиваются в `apps/api/app/core/logging.py`. По умолчанию используется структурированное логирование.

Уровни логирования:
- `DEBUG` - детальная отладочная информация
- `INFO` - общая информация о работе приложения
- `WARNING` - предупреждения
- `ERROR` - ошибки
- `CRITICAL` - критические ошибки

### Добавление нового endpoint

1. **Создайте роутер** в `apps/api/app/api/v1/routers/`:

```python
# apps/api/app/api/v1/routers/example.py
from fastapi import APIRouter

router = APIRouter(tags=["example"])

@router.get("/example")
async def get_example():
    return {"message": "Example endpoint"}
```

2. **Зарегистрируйте роутер** в `apps/api/app/api/v1/api.py`:

```python
from app.api.v1.routers import health, example

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(example.router)
```

3. **Проверьте endpoint**:
http://localhost:8000/api/v1/example