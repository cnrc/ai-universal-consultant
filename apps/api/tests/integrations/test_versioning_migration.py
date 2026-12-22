"""Миграционный тест: backfill active_document_version для существующих документов.

Спускает схему до 0021, вставляет документы в «легаси»-состоянии (без колонок
версионирования), поднимает схему до head и проверяет, что миграция 0022
проставила active_document_version = 1 для READY-документов — иначе они
испадуть из RAG-поиска (фильтр по active_document_version IS NOT NULL).
"""

import argparse
import asyncio
import logging
import uuid
from pathlib import Path

import alembic.command
import alembic.config
import pytest
from sqlalchemy import text

from app.core.config import settings

API_DIR = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


def _alembic_config() -> alembic.config.Config:
    cfg = alembic.config.Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    cfg.cmd_opts = argparse.Namespace(x=["test=true"])
    return cfg


async def test_migration_0025_expands_legacy_varchar_source_to_text(
    integration_session_factory,
):
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Migration tests must run only against test database. ")

    cfg = _alembic_config()

    def _downgrade_to_0024() -> None:
        alembic.command.downgrade(cfg, "0024")

    def _upgrade() -> None:
        alembic.command.upgrade(cfg, "head")

    async def _source_type():
        async with integration_session_factory() as session:
            return (
                await session.execute(
                    text(
                        "SELECT data_type, character_maximum_length "
                        "FROM information_schema.columns "
                        "WHERE table_name = 'knowledge_chunk' "
                        "AND column_name = 'source'"
                    )
                )
            ).one()

    try:
        await asyncio.to_thread(_downgrade_to_0024)
        legacy = await _source_type()
        assert legacy.data_type == "character varying"
        assert legacy.character_maximum_length == 500

        await asyncio.to_thread(_upgrade)
        widened = await _source_type()
        assert widened.data_type == "text"
        assert widened.character_maximum_length is None
    finally:
        await asyncio.to_thread(_upgrade)


async def test_migration_backfills_active_version_for_existing_ready_documents(
    integration_session_factory,
):
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Migration tests must run only against test database. ")

    cfg = _alembic_config()

    def _downgrade() -> None:
        alembic.command.downgrade(cfg, "0021")

    def _upgrade() -> None:
        alembic.command.upgrade(cfg, "head")

    ready_id = uuid.uuid4()
    failed_id = uuid.uuid4()

    try:
        await asyncio.to_thread(_downgrade)

        assert not logging.getLogger("app.tasks.tenant_limit").disabled

        async with integration_session_factory() as session:
            customer_id = (
                await session.execute(
                    text(
                        "INSERT INTO customer_account (name) "
                        "VALUES ('Migration Backfill Tenant') RETURNING id"
                    )
                )
            ).scalar_one()
            await session.execute(
                text(
                    "INSERT INTO knowledge_document "
                    "(id, customer_id, file_name, file_path, status) "
                    "VALUES (:doc_id, :customer_id, 'ready_legacy.txt', "
                    "'/tmp/ready_legacy.txt', 'ready')"
                ),
                {"doc_id": ready_id, "customer_id": customer_id},
            )
            await session.execute(
                text(
                    "INSERT INTO knowledge_document "
                    "(id, customer_id, file_name, file_path, status) "
                    "VALUES (:doc_id, :customer_id, 'failed_legacy.txt', "
                    "'/tmp/failed_legacy.txt', 'failed')"
                ),
                {"doc_id": failed_id, "customer_id": customer_id},
            )
            await session.commit()

        await asyncio.to_thread(_upgrade)

        async with integration_session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, status, document_version, "
                        "active_document_version "
                        "FROM knowledge_document "
                        "WHERE id IN (:ready_id, :failed_id)"
                    ),
                    {"ready_id": ready_id, "failed_id": failed_id},
                )
            ).all()

        by_id = {row.id: row for row in rows}
        assert by_id[ready_id].document_version == 1
        assert by_id[ready_id].active_document_version == 1
        assert by_id[failed_id].active_document_version is None
    finally:
        await asyncio.to_thread(_upgrade)
