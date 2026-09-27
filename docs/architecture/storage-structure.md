# Структура object storage (RustFS / S3)

API хранит файлы тенантов в S3-совместимом хранилище (RustFS), все операции загрузки и чтения проходят через `app/integrations/storage/`.
Реализация: **boto3** и протокол `StorageClient`, смена провайдера выполняется только через конфигурацию.

## Схема bucket (MVP)

|||
|-----------|--------------|
| Bucket | Один общий bucket (`STORAGE_BUCKET`, по умолчанию `ai-platform`) |
| Доступ | Приватный, публичных URL объектов нет |
| Изоляция тенантов | Обязательный префикс ключей `customers/{customer_id}/` |

Имя bucket не входит в object key - boto3 получает `Bucket` и `Key` отдельно.

## Соглашение об именах

Ключи объектов формируются только через `build_object_key()` в `app/integrations/storage/paths.py`.

```text
customers/{customer_id}/prices/{file_name}
customers/{customer_id}/knowledge/{document_id}/{file_name}
customers/{customer_id}/exports/{file_name}
```

### Примеры

| Категория | Пример ключа |
|-----------|--------------|
| Прайсы (`prices`) | `customers/550e8400-e29b-41d4-a716-446655440000/prices/catalog-2025.xlsx` |
| База знаний (`knowledge`) | `customers/550e8400-e29b-41d4-a716-446655440000/knowledge/7c9e6679-7425-40de-944b-e07fc1f90ae7/manual.pdf` |
| Экспорты (`exports`) | `customers/550e8400-e29b-41d4-a716-446655440000/exports/leads-2025-05.csv` |

### Правила для имени файла

- Запрещены разделители пути (`/`, `\`) и `..`
- Запрещены управляющие символы
- После `strip()` имя не пустое
- Для `knowledge` обязателен `document_id`, для `prices` и `exports` запрещён

## Изоляция файлов по тенанту

1. `customer_id` никогда не берётся из тела запроса, только из JWT (админка) или API key (виджет/Telegram).
2. Сервисы явно передают `customer_id` в `build_object_key()`.
3. В PostgreSQL хранится полный object key (например, `knowledge_document.file_path`), а не публичный URL.

## Типы файлов на MVP

| Категория | Типичные форматы | Назначение |
|-----------|------------------|------------|
| `prices` | `.xlsx`, `.csv` | Загрузка прайс-листов для разбора в `price_item` |
| `knowledge` | `.pdf`, `.docx`, `.txt`, `.xlsx` | Исходники документов базы знаний для RAG-индексации |
| `exports` | `.csv`, `.json`, `.xlsx` | Сгенерированные отчёты и выгрузки данных |

Бинарное содержимое в S3-хранилище, метаданные и статус обработки в PostgreSQL.

## Конфигурация

Переменные в `.env`:

| Переменная | Описание | Значение для разработки |
|------------|----------|------------------|
| `STORAGE_ENDPOINT` | URL S3 API | `http://localhost:9000` |
| `STORAGE_ACCESS_KEY` | Access key | `rustfsadmin` |
| `STORAGE_SECRET_KEY` | Secret key | `rustfsadmin` |
| `STORAGE_BUCKET` | Имя bucket | `ai-platform` |
| `STORAGE_REGION` | Регион для boto3 | `us-east-1` |
| `STORAGE_USE_SSL` | Использовать HTTPS | `false` |
| `STORAGE_FORCE_PATH_STYLE` | Path-style addressing | `true` |

В `.env` значения `STORAGE_ACCESS_KEY` и `STORAGE_SECRET_KEY` берутся из переменных сервиса
`RUSTFS_ACCESS_KEY` и `RUSTFS_SECRET_KEY`, поэтому менять их нужно согласованно.

Загрузка настроек: `from app.core.config import settings`.

## Локальная разработка

### Запуск хранилища

Из корня репозитория:

```bash
docker compose up -d rustfs
```

- API: `http://localhost:9000`
- Консоль: `http://localhost:9001` (логин и пароль — `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` из `.env`)

### Запуск тестов

```bash
cd apps/api
pip install -r requirements.txt

# Юнит-тесты (хранилище не нужно)
pytest tests/integrations/storage/test_paths.py -v

# Интеграционные: загрузка + чтение
pytest -m integration tests/integrations/storage/test_storage_integration.py -v
```

Интеграционные тесты автоматически пропускаются, если хранилище недоступно.