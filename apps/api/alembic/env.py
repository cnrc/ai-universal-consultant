"""
Конфигурация Alembic для async SQLAlchemy.

Использует паттерн run_async_migrations с AsyncEngine.
"""

import asyncio
import re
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
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def process_revision_directives(context, revision, directives):
    """Генерирует последовательные revision ID с ведущими нулями (0001, 0002, ...)."""
    if not directives:
        return

    latest_rev = 0
    versions_dir = Path(__file__).parent / "versions"
    if versions_dir.exists():
        for f in versions_dir.glob("*.py"):
            if f.stem.startswith("__"):
                continue
            m = re.match(r"\d{8}_(\d{4})_", f.stem)
            if m:
                rev_num = int(m.group(1))
                if rev_num > latest_rev:
                    latest_rev = rev_num

    script = directives[0]
    if hasattr(script, "rev_id"):
        script.rev_id = f"{latest_rev + 1:04d}"


def run_migrations_offline() -> None:
    """Настройка контекста для revision без БД"""
    context.configure(
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=False,
        process_revision_directives=process_revision_directives,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    """Запускает миграции через синхронное соединение."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=False,
        process_revision_directives=process_revision_directives,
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


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
