"""Регрессия: engine не должен переживать event loop между задачами.

Celery выполняет каждую задачу в своём asyncio.run() и закрывает loop. С
пулом соединение остаётся жить между задачами и следующий asyncio.run
получает его привязанным к уже закрытому loop.

Требуется запущенный PostgreSQL:
  docker compose up -d postgresql
"""

import asyncio
from importlib import import_module

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import settings

engine_module = import_module("app.db.engine")


async def _select_one(session: AsyncSession) -> int:
    result = await session.execute(text("SELECT 1"))
    value: int = result.scalar_one()
    return value


@pytest.mark.integration
def test_engine_survives_separate_event_loops(monkeypatch):
    """Два последовательных asyncio.run в одном процессе — как две задачи."""
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Integration tests must run only against test database. ")

    monkeypatch.setattr(settings, "DATABASE_URL", settings.TEST_DATABASE_URL)
    monkeypatch.setattr(settings, "DB_USE_POOL", False)

    engine = engine_module._create_engine()
    assert isinstance(
        engine.pool, NullPool
    ), "Celery-воркер должен работать без пула, иначе соединение переживёт loop"
    session_local = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def _query() -> int:
        async with session_local() as session:
            return await _select_one(session)

    try:
        assert asyncio.run(_query()) == 1
        assert asyncio.run(_query()) == 1
    finally:
        asyncio.run(engine.dispose())


@pytest.mark.integration
def test_reusing_pooled_engine_fails_across_event_loops(monkeypatch):
    """Документирует причину флага: с пулом второй запуск нерабочий.

    Тест не проверяет поведение приложения, а фиксирует точный механизм
    поломки, чтобы удаление DB_USE_POOL=false из воркеров было заметным.
    """
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Integration tests must run only against test database. ")

    monkeypatch.setattr(settings, "DATABASE_URL", settings.TEST_DATABASE_URL)
    monkeypatch.setattr(settings, "DB_USE_POOL", True)

    engine = engine_module._create_engine()
    session_local = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def _query() -> int:
        async with session_local() as session:
            return await _select_one(session)

    async def _warm_the_pool() -> None:
        assert await _query() == 1

    try:
        asyncio.run(_warm_the_pool())
        with pytest.raises(Exception, match="loop"):
            asyncio.run(_query())
    finally:
        try:
            asyncio.run(engine.dispose())
        except Exception:
            # Соединение из мёртвого loop не закрывается — это часть поломки.
            pass
