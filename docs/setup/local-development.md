# Локальная разработка

## Поднятие локального окружения

```bash
# 1. Скопировать и настроить .env файл
cp .env.example .env

# 2. Собрать и запустить все сервисы с сборкой образов
docker-compose up -d --build

# 3. Проверить, что все контейнеры работают
docker-compose ps
```

> При дальнейшей проверке стоит загрузить в оболочку перемеменные из .env
> ```bash
> set -a && source .env && set +a
> ```

## Применение миграции

> При запуске контейнеров, миграция происходит автоматически

```bash
# Выполнение миграции внутри контейнера backend
docker-compose exec backend alembic upgrade head

# Проверка текущей миграции
docker-compose exec backend alembic current
```

## Проверка /health

```bash
curl http://localhost:${BACKEND_PORT}/health
```

## Проверка Redis

```bash
docker-compose exec redis redis-cli -a ${REDIS_PASSWORD} ping
```

## Проверка MinIO

```bash
curl http://localhost:${MINIO_API_PORT}/minio/health/live
```

## Проверка Celery workers

```bash
docker-compose exec celery-worker-heavy celery -A app.tasks.celery_app inspect ping
docker-compose exec celery-worker-light celery -A app.tasks.celery_app inspect ping
```

## Запуск admin и widget через docker-compose

> admin и widget запускаются в docker-compose

## Приёмочные проверки инфраструктуры (Nginx + Compose)

### Автоматический smoke-тест

Все критерии приёмки проверяются одним скриптом:

```bash
./scripts/smoke-infra.sh
```

Скрипт сам выполняет `docker compose up -d` и завершается с кодом 0,
только если все проверки прошли.

### Ручные проверки

| Критерий | Команда |
| --- | --- |
| Конфигурация nginx валидна | `docker compose exec nginx nginx -t` |
| Healthcheck Nginx | `docker compose ps` (nginx → `(healthy)`) и `curl -sf http://localhost:${NGINX_PORT}/health` |
| Маршрут `/` (admin) | `curl -iL http://localhost:${NGINX_PORT}/` (неавторизованному — 307 → `/login`) |
| Маршрут `/api` (backend) | `curl -sf http://localhost:${NGINX_PORT}/api/v1/health` |
| Маршрут `/widget` + обновление без 404 | `curl -sf http://localhost:${NGINX_PORT}/widget` (дважды) |
| Маршрут `/settings/widget` (admin-страница управления виджетом) + обновление без 404 | `curl -sf http://localhost:${NGINX_PORT}/settings/widget` (дважды) |
| Статические ресурсы `/widget` | извлечь `src`/`href` с `/_next/` из HTML и запросить каждый |
| Авторизация admin через Nginx | `curl -X POST http://localhost:${NGINX_PORT}/api/v1/auth/login -d 'username=...&password=...'` |
| Загрузка/скачивание файлов через Nginx | `curl -F file=@test.pdf .../api/v1/knowledge/documents` и `GET .../{id}/download` |
| Нет внутренних адресов в ответах | `grep -E 'minio:9000|backend:8000' <ответы>` — пусто |

> `NGINX_PORT` берётся из `.env` (по умолчанию 10000).
> Для login нужен пользователь: при чистом окружении создайте админа
> (`docker compose exec backend python -c "..."` — либо запустите smoke-тест,
> он сделает это автоматически).
