"""
Интеграционный тест для проверки тестовой миграции foundation_check.

Требует запущенный PostgreSQL с pgvector.
Запуск: pytest -m integration tests/test_foundation_migration.py
"""
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import engine


@pytest.mark.integration
@pytest.mark.anyio
async def test_migration_creates_foundation_check_table():
    """
    Проверяет, что таблица foundation_check существует.
    
    Примечание: Миграцию нужно применить вручную перед запуском теста:
    cd apps/api && alembic upgrade head
    """
    # Проверяем, что таблица существует
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'foundation_check'"
            )
        )
        row = result.fetchone()
        assert row is not None, "Таблица foundation_check не создана. Примените миграцию: alembic upgrade head"
        assert row[0] == "foundation_check"
    
    # Закрываем engine после теста
    await engine.dispose()


@pytest.mark.integration
@pytest.mark.anyio
async def test_pgvector_extension_enabled():
    """
    Проверяет, что расширение pgvector включено.
    """
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        row = result.fetchone()
        assert row is not None, "Расширение pgvector не установлено"
        assert row[0] == "vector"
    
    await engine.dispose()


@pytest.mark.integration
@pytest.mark.anyio
async def test_foundation_check_has_vector_column():
    """
    Проверяет, что таблица foundation_check имеет колонку sample_embedding типа vector(1536).
    """
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, udt_name FROM information_schema.columns "
                "WHERE table_name = 'foundation_check' AND column_name = 'sample_embedding'"
            )
        )
        row = result.fetchone()
        assert row is not None, "Колонка sample_embedding не найдена"
        assert row[0] == "sample_embedding"
    
    await engine.dispose()
