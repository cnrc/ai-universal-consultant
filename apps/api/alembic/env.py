"""
Конфигурация Alembic для async SQLAlchemy.

Использует паттерн run_async_migrations с AsyncEngine.
"""

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

# Добавляем корневую директорию проекта в sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def do_run_migrations(connection):
    """Запускает миграции через синхронное соединение."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=False,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Создаёт async engine и применяет миграции."""
    use_test_db = (
        context.get_x_argument(as_dictionary=True).get("test", "").lower() == "true"
    )
    db_url = settings.TEST_DATABASE_URL if use_test_db else settings.DATABASE_URL
    connectable = create_async_engine(db_url, echo=False)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Точка входа для online-миграций."""
    asyncio.run(run_async_migrations())


run_migrations_online()
