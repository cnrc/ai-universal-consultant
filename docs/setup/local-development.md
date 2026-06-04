# Локалная разработка

## Поднятие локального окружения

```bash
# 1. Скопировать и настроить .env файл
cp .env.example .env

# 2. Собрать и запустить все сервисы с сборкой образов
docker-compose up -d --build

# 3. Проверить, что все контейнеры работают
docker-compose ps
```

> При дальнейшей проверка стоит загрузить в оболочку премеменные из .env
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

## Проверка Celery worker

```bash
docker-compose exec celery-worker celery -A app.tasks.celery_app inspect ping
```

## Запуск admin и widget рядом с compose-окружением

> admin и widget запускаются в docker-compose
