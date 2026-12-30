"""Миграции 0026/0027: legacy-подключения, доставка update, dedup и cleanup.

Спускаем схему до 0023, вставляем legacy-строки (как после старого seed/.env),
поднимаем head (0024–0027) и проверяем:
- наличие webhook_secret_token НЕ делает legacy-подключение «настроенным»:
  строки получают legacy_unverified, configured_at/verified_at = NULL;
- is_active/секрет/токен сохраняются (рабочие legacy-подключения не теряются);
- bot_telegram_id NULL допускается для нескольких legacy-строк, но
  не-NULL значения уникальны глобально;
- telegram_processed_update получает telegram_bot_id и уникальность
  (telegram_bot_id, update_id), старый уникальный ключ по bot_id снят;
- таблица telegram_webhook_removal создаётся;
- downgrade возвращает старую схему.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path

import alembic.command
import alembic.config
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.crypto import encrypt_value
from app.core.encrypted_column import (
    ENCRYPTED_TEXT_PREFIX,
    decrypt_text_at_rest,
)

API_DIR = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


def _alembic_config() -> alembic.config.Config:
    cfg = alembic.config.Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    cfg.cmd_opts = argparse.Namespace(x=["test=true"])
    return cfg


async def test_legacy_processed_update_backfill_after_recovery_and_bot_index(
    integration_session_factory, monkeypatch
):
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Migration tests must run only against test database. ")

    from app.api.v1.routers.telegram import telegram_webhook
    from app.schemas.telegram import (
        TelegramChat,
        TelegramMessage,
        TelegramUpdate,
        TelegramUser,
    )
    from app.services.telegram import TelegramService
    from app.services.telegram_recovery import recover_legacy_telegram_connections

    cfg = _alembic_config()

    def _downgrade() -> None:
        alembic.command.downgrade(cfg, "0023")

    def _upgrade() -> None:
        alembic.command.upgrade(cfg, "head")

    try:
        await asyncio.to_thread(_downgrade)
        org_id = uuid.uuid4()
        agent_id = uuid.uuid4()
        legacy1 = uuid.uuid4()
        secret_token = encrypt_value("111111111:AAH_legacy_0123456789abcdefghij")
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        async with integration_session_factory() as session:
            await session.execute(
                text("INSERT INTO customer_account (id, name) VALUES (:id, :name)"),
                {"id": org_id, "name": f"Legacy Dedup Org {org_id}"},
            )
            await session.execute(
                text(
                    "INSERT INTO agent (id, customer_id, name) "
                    "VALUES (:id, :cid, 'Legacy dedup agent')"
                ),
                {"id": agent_id, "cid": org_id},
            )
            await session.execute(
                text(
                    "INSERT INTO telegram_bot_config "
                    "(id, customer_id, agent_id, bot_token_encrypted, "
                    " bot_username, webhook_secret_token, is_active, "
                    " created_at, updated_at) "
                    "VALUES (:id, :cid, :aid, :token, 'legacy_bot', "
                    " 'legacy_secret', true, :now, :now)"
                ),
                {
                    "id": legacy1,
                    "cid": org_id,
                    "aid": agent_id,
                    "token": secret_token,
                    "now": now,
                },
            )
            await session.execute(
                text(
                    "INSERT INTO telegram_processed_update "
                    "(bot_id, update_id) VALUES (:bot_id, 42)"
                ),
                {"bot_id": legacy1},
            )
            await session.commit()

        await asyncio.to_thread(_upgrade)

        async with integration_session_factory() as session:
            index_names = (
                (
                    await session.execute(
                        text(
                            "SELECT indexname FROM pg_indexes "
                            "WHERE tablename = 'telegram_processed_update'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "ix_telegram_processed_update_bot_id" in index_names

            report = await recover_legacy_telegram_connections(
                session, verify_credentials=False
            )
            assert report["resolved"] == 1

            processed = (
                await session.execute(
                    text(
                        "SELECT telegram_bot_id, status FROM telegram_processed_update "
                        "WHERE bot_id = :b AND update_id = 42"
                    ),
                    {"b": legacy1},
                )
            ).one()
            assert processed.telegram_bot_id == 111111111
            assert processed.status == "delivered"

        handled: list[str] = []

        async def fake_handle(
            self,
            bot_config,
            chat_id,
            text,
            from_id,
            from_name,
            bot_token=None,
            using_pending=False,
        ):
            handled.append(text)

        monkeypatch.setattr(TelegramService, "handle_webhook", fake_handle)
        payload = TelegramUpdate(
            update_id=42,
            message=TelegramMessage(
                message_id=1,
                **{"from": TelegramUser(id=777, first_name="Client")},
                chat=TelegramChat(id=555, type="private"),
                date=0,
                text="Повторная доставка",
            ),
        )
        async with integration_session_factory() as session:
            result = await telegram_webhook(
                bot_id=legacy1,
                payload=payload,
                db=session,
                x_telegram_bot_api_secret_token="legacy_secret",
            )
        assert result.status == "ignored (legacy bot requires reconnection)"
        assert handled == []

        async with integration_session_factory() as session:
            await session.execute(
                text("DELETE FROM telegram_processed_update WHERE bot_id = :b"),
                {"b": legacy1},
            )
            await session.execute(
                text("DELETE FROM telegram_bot_config WHERE id = :b"),
                {"b": legacy1},
            )
            await session.execute(
                text("DELETE FROM agent WHERE id = :a"), {"a": agent_id}
            )
            await session.execute(
                text("DELETE FROM customer_account WHERE id = :c"), {"c": org_id}
            )
            await session.commit()

        await asyncio.to_thread(_downgrade)
        async with integration_session_factory() as session:
            index_names = (
                (
                    await session.execute(
                        text(
                            "SELECT indexname FROM pg_indexes "
                            "WHERE tablename = 'telegram_processed_update'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "ix_telegram_processed_update_bot_id" not in index_names
    finally:
        await asyncio.to_thread(_upgrade)


async def test_telegram_migration_handles_legacy_rows_and_constraints(
    integration_session_factory,
):
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Migration tests must run only against test database. ")

    cfg = _alembic_config()

    def _downgrade() -> None:
        alembic.command.downgrade(cfg, "0023")

    def _upgrade() -> None:
        alembic.command.upgrade(cfg, "head")

    try:
        await asyncio.to_thread(_downgrade)

        org_id = uuid.uuid4()
        agent1 = uuid.uuid4()
        agent2 = uuid.uuid4()
        legacy1 = uuid.uuid4()
        legacy2 = uuid.uuid4()
        secret_token = encrypt_value("111111111:AAH_legacy_0123456789abcdefghij")
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)

        async with integration_session_factory() as session:
            await session.execute(
                text("INSERT INTO customer_account (id, name) " "VALUES (:id, :name)"),
                {"id": org_id, "name": f"Legacy Migration Org {org_id}"},
            )
            for idx, agent_id in enumerate((agent1, agent2)):
                await session.execute(
                    text(
                        "INSERT INTO agent (id, customer_id, name) "
                        "VALUES (:id, :cid, :name)"
                    ),
                    {"id": agent_id, "cid": org_id, "name": f"Legacy agent {idx}"},
                )
            # Две legacy-строки с секретом (как после старого setup-webhook):
            # одна активная, одна выключенная.
            for bot_id, agent_id, active in (
                (legacy1, agent1, True),
                (legacy2, agent2, False),
            ):
                await session.execute(
                    text(
                        "INSERT INTO telegram_bot_config "
                        "(id, customer_id, agent_id, bot_token_encrypted, "
                        " bot_username, webhook_secret_token, is_active, "
                        " created_at, updated_at) "
                        "VALUES (:id, :cid, :aid, :token, 'legacy_bot', "
                        " 'legacy_secret', :active, :now, :now)"
                    ),
                    {
                        "id": bot_id,
                        "cid": org_id,
                        "aid": agent_id,
                        "token": secret_token,
                        "active": active,
                        "now": now,
                    },
                )
            await session.execute(
                text(
                    "INSERT INTO telegram_processed_update "
                    "(bot_id, update_id) VALUES (:bot_id, 42)"
                ),
                {"bot_id": legacy1},
            )
            await session.commit()

        await asyncio.to_thread(_upgrade)

        async with integration_session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, bot_telegram_id, webhook_status, "
                        "webhook_configured_at, webhook_verified_at, "
                        "webhook_last_error, is_active, webhook_secret_token, "
                        "bot_token_encrypted, pending_operation "
                        "FROM telegram_bot_config "
                        "WHERE id IN (:l1, :l2)"
                    ),
                    {"l1": legacy1, "l2": legacy2},
                )
            ).all()
            by_id = {row.id: row for row in rows}
            first, second = by_id[legacy1], by_id[legacy2]
            assert first.webhook_status == "legacy_unverified"
            assert second.webhook_status == "legacy_unverified"
            assert first.webhook_configured_at is None
            assert first.webhook_verified_at is None
            assert first.webhook_last_error is None
            assert first.is_active is True
            assert second.is_active is False
            # Webhook secret зашифрован в БД (миграция 0029), но читается
            # приложением/ORM как исходное значение.
            assert first.webhook_secret_token != "legacy_secret"
            assert first.webhook_secret_token.startswith(ENCRYPTED_TEXT_PREFIX)
            assert decrypt_text_at_rest(first.webhook_secret_token) == "legacy_secret"
            assert bytes(first.bot_token_encrypted) == secret_token
            assert first.bot_telegram_id is None
            assert second.bot_telegram_id is None
            assert first.pending_operation is None

            processed = (
                await session.execute(
                    text(
                        "SELECT bot_id, telegram_bot_id, update_id "
                        "FROM telegram_processed_update WHERE bot_id = :b"
                    ),
                    {"b": legacy1},
                )
            ).one()
            assert processed.bot_id == legacy1
            assert processed.telegram_bot_id is None
            assert processed.update_id == 42

            # Таблица очереди снятия webhook создана.
            await session.execute(
                text(
                    "INSERT INTO telegram_webhook_removal "
                    "(customer_id, source_config_id, bot_telegram_id, "
                    " bot_token_encrypted, reason, attempts) "
                    "VALUES (:cid, :cfg, 111111111, :token, 'replace', 1)"
                ),
                {"cid": org_id, "cfg": legacy1, "token": secret_token},
            )
            await session.commit()

            # Глобальная уникальность не-NULL bot_telegram_id для не-legacy
            # строк (legacy-подключения игнорируются до переподключения).
            await session.execute(
                text(
                    "UPDATE telegram_bot_config SET webhook_status = 'configured' "
                    "WHERE id IN (:a, :b)"
                ),
                {"a": legacy1, "b": legacy2},
            )
            await session.execute(
                text(
                    "UPDATE telegram_bot_config SET bot_telegram_id = 777001 "
                    "WHERE id = :id"
                ),
                {"id": legacy1},
            )
            await session.commit()
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "UPDATE telegram_bot_config SET bot_telegram_id = 777001 "
                        "WHERE id = :id"
                    ),
                    {"id": legacy2},
                )
            await session.rollback()
            # Несколько NULL всё ещё допустимы; возвращаем legacy1 в NULL.
            await session.execute(
                text(
                    "UPDATE telegram_bot_config SET bot_telegram_id = NULL "
                    "WHERE id = :id"
                ),
                {"id": legacy1},
            )
            await session.commit()

            # Новый ключ дедупликации: (telegram_bot_id, update_id).
            await session.execute(
                text(
                    "UPDATE telegram_processed_update "
                    "SET telegram_bot_id = 777002 WHERE bot_id = :b"
                ),
                {"b": legacy1},
            )
            await session.execute(
                text(
                    "INSERT INTO telegram_processed_update "
                    "(bot_id, telegram_bot_id, update_id) "
                    "VALUES (:b, 777003, 42)"
                ),
                {"b": legacy2},
            )
            await session.commit()
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO telegram_processed_update "
                        "(bot_id, telegram_bot_id, update_id) "
                        "VALUES (:b, 777002, 42)"
                    ),
                    {"b": legacy2},
                )
            await session.rollback()

            # Чистим тестовые данные, чтобы проверить downgrade без конфликтов.
            await session.execute(
                text("DELETE FROM telegram_webhook_removal WHERE customer_id = :cid"),
                {"cid": org_id},
            )
            await session.execute(
                text("DELETE FROM telegram_processed_update WHERE bot_id IN (:a, :b)"),
                {"a": legacy1, "b": legacy2},
            )
            await session.execute(
                text("DELETE FROM telegram_bot_config WHERE id IN (:a, :b)"),
                {"a": legacy1, "b": legacy2},
            )
            await session.execute(
                text("DELETE FROM agent WHERE id IN (:a, :b)"),
                {"a": agent1, "b": agent2},
            )
            await session.execute(
                text("DELETE FROM customer_account WHERE id = :cid"),
                {"cid": org_id},
            )
            await session.commit()

        await asyncio.to_thread(_downgrade)
        async with integration_session_factory() as session:
            columns = (
                (
                    await session.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'telegram_bot_config'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "bot_telegram_id" not in columns
            assert "webhook_status" not in columns
            tables = (
                (
                    await session.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_name = 'telegram_webhook_removal'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert tables == []
    finally:
        await asyncio.to_thread(_upgrade)


async def test_downgrade_0027_blocks_on_legacy_active_bot_id_duplicate(
    integration_session_factory,
):
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Migration tests must run only against test database. ")

    cfg = _alembic_config()

    def _upgrade() -> None:
        alembic.command.upgrade(cfg, "head")

    def _downgrade(revision: str) -> None:
        alembic.command.downgrade(cfg, revision)

    org_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    agent2_id = uuid.uuid4()
    legacy_id = uuid.uuid4()
    active_id = uuid.uuid4()
    token = encrypt_value("111111111:AAH_legacy_dup_0123456789abcdefghij")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    try:
        await asyncio.to_thread(_upgrade)
        # Сначала спускаемся до 0027 (снимает только колонки 0028), чтобы
        # проверить именно downgrade 0027 на данных, разрешённых 0027.
        await asyncio.to_thread(_downgrade, "0027")

        async with integration_session_factory() as session:
            await session.execute(
                text("INSERT INTO customer_account (id, name) VALUES (:id, :name)"),
                {"id": org_id, "name": f"Downgrade Dup Org {org_id}"},
            )
            await session.execute(
                text(
                    "INSERT INTO agent (id, customer_id, name) "
                    "VALUES (:id, :cid, 'Downgrade dup agent')"
                ),
                {"id": agent_id, "cid": org_id},
            )
            await session.execute(
                text(
                    "INSERT INTO agent (id, customer_id, name) "
                    "VALUES (:id, :cid, 'Downgrade dup agent 2')"
                ),
                {"id": agent2_id, "cid": org_id},
            )
            await session.execute(
                text(
                    "INSERT INTO telegram_bot_config "
                    "(id, customer_id, agent_id, bot_token_encrypted, "
                    " bot_telegram_id, bot_username, webhook_secret_token, "
                    " webhook_status, is_active, created_at, updated_at) "
                    "VALUES (:id, :cid, :aid, :token, 111111111, 'legacy_bot', "
                    " 'legacy_secret', 'legacy_unverified', true, :now, :now)"
                ),
                {
                    "id": legacy_id,
                    "cid": org_id,
                    "aid": agent_id,
                    "token": token,
                    "now": now,
                },
            )
            await session.execute(
                text(
                    "INSERT INTO telegram_bot_config "
                    "(id, customer_id, agent_id, bot_token_encrypted, "
                    " bot_telegram_id, bot_username, webhook_secret_token, "
                    " webhook_status, is_active, webhook_verified_at, "
                    " created_at, updated_at) "
                    "VALUES (:id, :cid, :aid, :token, 111111111, 'active_bot', "
                    " 'active_secret', 'configured', true, :now, :now, :now)"
                ),
                {
                    "id": active_id,
                    "cid": org_id,
                    "aid": agent2_id,
                    "token": token,
                    "now": now,
                },
            )
            await session.commit()

        with pytest.raises(Exception) as exc_info:
            await asyncio.to_thread(_downgrade, "0026")
        assert "0027" in str(exc_info.value)
        assert "111111111" in str(exc_info.value)

        # Схема не должна частично откатиться: остаёмся на 0027.
        async with integration_session_factory() as session:
            version = (
                await session.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert version == "0027"
            columns = (
                (
                    await session.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'telegram_bot_config'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "webhook_secret_verified_at" in columns

        # Устраняем конфликт (удаляем дублирующую активную строку) — downgrade
        # проходит штатно.
        async with integration_session_factory() as session:
            await session.execute(
                text("DELETE FROM telegram_bot_config WHERE id = :id"),
                {"id": active_id},
            )
            await session.commit()
        await asyncio.to_thread(_downgrade, "0026")
        async with integration_session_factory() as session:
            version = (
                await session.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert version == "0026"
            columns = (
                (
                    await session.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'telegram_bot_config'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "webhook_secret_verified_at" not in columns
    finally:
        await asyncio.to_thread(_upgrade)
        async with integration_session_factory() as session:
            await session.execute(
                text("DELETE FROM telegram_processed_update WHERE bot_id IN (:a, :b)"),
                {"a": legacy_id, "b": active_id},
            )
            await session.execute(
                text("DELETE FROM telegram_bot_config WHERE id IN (:a, :b)"),
                {"a": legacy_id, "b": active_id},
            )
            await session.execute(
                text("DELETE FROM agent WHERE id IN (:a, :b)"),
                {"a": agent_id, "b": agent2_id},
            )
            await session.execute(
                text("DELETE FROM customer_account WHERE id = :id"), {"id": org_id}
            )
            await session.commit()
