"""Тесты выбора пула соединений для AsyncEngine.

Пул в Celery-воркере ломает задачи: каждая задача выполняется в своём
event loop, который закрывается по завершении, а соединение asyncpg остаётся
в пуле привязанным к мёртвому loop. Следующая задача получает соединение и
падает с "got Future ... attached to a different loop".
"""

import sys
from importlib import import_module

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from app.core.config import settings

# conftest подменяет app.db.engine моком, поэтому берём настоящий модуль
# из sys.modules, а не через атрибут пакета.
engine_module = import_module("app.db.engine")
session_module = import_module("app.db.session")


@pytest.fixture(autouse=True)
def _pretend_api_process(monkeypatch):
    """Снять автоопределение воркера, чтобы тесты проверяли только флаг."""
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/uvicorn", "app.main:app"])


class TestPoolSelection:
    def test_disabled_pool_yields_null_pool(self, monkeypatch):
        monkeypatch.setattr(settings, "DB_USE_POOL", False)

        assert isinstance(engine_module._create_engine().pool, NullPool)

    def test_enabled_pool_yields_queue_pool(self, monkeypatch):
        monkeypatch.setattr(settings, "DB_USE_POOL", True)

        assert isinstance(engine_module._create_engine().pool, AsyncAdaptedQueuePool)

    def test_celery_worker_forces_null_pool_without_flag(self, monkeypatch):
        """Забытый DB_USE_POOL не должен возвращать баг в воркере."""
        monkeypatch.setattr(settings, "DB_USE_POOL", True)
        monkeypatch.setattr(
            sys, "argv", ["celery", "-A", "app.tasks.celery_app", "worker"]
        )

        assert isinstance(engine_module._create_engine().pool, NullPool)

    def test_celery_beat_keeps_queue_pool(self, monkeypatch):
        """Beat задачи не исполняет, пул ему не мешает."""
        monkeypatch.setattr(settings, "DB_USE_POOL", True)
        monkeypatch.setattr(
            sys, "argv", ["celery", "-A", "app.tasks.celery_app", "beat"]
        )

        assert isinstance(engine_module._create_engine().pool, AsyncAdaptedQueuePool)

    def test_creation_does_not_touch_the_database(self, monkeypatch):
        """Конструирование engine не должно открывать соединение.

        DATABASE_URL в тестовом окружении указывает на неподнятую БД, поэтому
        сам факт возврата engine без исключения подтверждает ленивость.
        """
        monkeypatch.setattr(settings, "DB_USE_POOL", False)

        assert isinstance(engine_module._create_engine(), AsyncEngine)


class TestSharedSessionFactory:
    """Модули задач не должны создавать собственные engine."""

    def test_prices_uses_shared_session_factory(self):
        from app.tasks import prices

        assert prices.SessionLocal is session_module.SessionLocal

    def test_notifications_use_shared_session_factory(self):
        from app.tasks import notifications

        assert notifications.SessionLocal is session_module.SessionLocal

    def test_task_modules_have_no_own_engine(self):
        from app.tasks import notifications, prices

        assert not hasattr(prices, "engine")
        assert not hasattr(notifications, "engine")
