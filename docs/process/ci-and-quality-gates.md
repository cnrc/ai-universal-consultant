# CI/CD и Quality Gates

## Обзор

В проекте настроен автоматический CI-пайплайн, который запускается на каждый PR и push в `main`/`develop`. Пайплайн гарантирует качество кода через систему обязательных проверок (quality gates).

## Локальный запуск проверок

### Backend (apps/api)

```bash
# Перейти в директорию API
cd apps/api

# Установка зависимостей (единожды)
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Линтинг (ruff)
ruff check .

# Автоисправление ошибок линтинга
ruff check --fix .

# Форматирование (black check)
black --check .

# Автоформатирование (если нужно исправить)
black .

# Проверка типов (mypy)
mypy .

# Запуск тестов
pytest

# Запуск тестов с покрытием
pytest --cov=. --cov-report=term-missing

# Запуск всех проверок одной командой
ruff check . && black --check . && mypy . && pytest
```

### Frontend (apps/widget и apps/admin)

```bash
# Перейти в директорию приложения
cd apps/widget   # или cd apps/admin

# Установка зависимостей (единожды)
npm ci

# Линтинг
npm run lint

# Автоисправление ошибок линтинга (если поддерживается конфигом)
npm run lint -- --fix

# Проверка типов
npm run typecheck

# Сборка
npm run build

# Запуск всех проверок одной командой
npm run lint && npm run typecheck && npm run build
```
