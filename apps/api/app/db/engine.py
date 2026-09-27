"""Синглтон AsyncEngine для всего приложения."""

import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

_VALID_SCHEME = "postgresql+asyncpg://"


def _running_in_celery_worker() -> bool:
    """Определить, что процесс запущен как ``celery worker``.

    Страховка на случай, если DB_USE_POOL не выставлен в окружении сервиса:
    забытый флаг возвращает баг с event loop, а он проявляется только в логах
    воркера спустя минуты после старта.
    """
    argv = [arg for arg in sys.argv[:2] if arg]
    launched_via_celery_cli = any(
        Path(arg).name in ("celery", "celery.exe", "__main__.py") for arg in argv
    )
    return launched_via_celery_cli and "worker" in sys.argv


def _create_engine() -> AsyncEngine:
    url = settings.DATABASE_URL
    if not url or not url.startswith(_VALID_SCHEME):
        raise ValueError(
            f"DATABASE_URL должен начинаться с '{_VALID_SCHEME}'. " f"Получено: {url!r}"
        )
    if not settings.DB_USE_POOL or _running_in_celery_worker():
        # Celery выполняет каждую задачу в своём asyncio.run() и закрывает event
        # loop по завершении. Соединение asyncpg привязано к тому loop, в котором
        # было создано, поэтому пул переживать loop не может: повторное использование
        # соединения из прошлой задачи падает с "attached to a different loop".
        # С NullPool соединение живёт ровно внутри одной задачи.
        return create_async_engine(url, poolclass=NullPool, pool_pre_ping=True)
    # pool_size и max_overflow используют значения по умолчанию (5 и 10)
    return create_async_engine(url, pool_pre_ping=True)


engine: AsyncEngine = _create_engine()
