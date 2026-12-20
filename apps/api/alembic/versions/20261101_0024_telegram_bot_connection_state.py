"""Состояние подключения Telegram-бота через админ-панель

Добавляет данные бота из getMe (bot_telegram_id, bot_first_name, verified_at),
состояние webhook (webhook_status, webhook_configured_at, webhook_verified_at,
webhook_last_error, last_operation_error), безопасное двухфазное подключение
(pending_* поля), уникальность реального Telegram-бота, дедупликацию
обновлений по (telegram_bot_id, update_id), очередь снятия webhook
(telegram_webhook_removal) и ON DELETE CASCADE для agent_id.

Legacy-строки (созданные старым seed/.env) не шифруются SQL-миграцией и не
могут получить bot_telegram_id здесь: они помечаются webhook_status =
'legacy_unverified' (наличие webhook_secret_token НЕ считается доказательством
настроенного webhook) и восстанавливаются приложением
(app.scripts.recover_telegram_connections) и/или явной проверкой в админке.

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-01 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

AGENT_FK = "telegram_bot_config_agent_id_fkey"
OLD_PROCESSED_UQ = "uq_telegram_processed_update"
NEW_PROCESSED_UQ = "uq_telegram_processed_update_telegram_bot_update"


def upgrade() -> None:
    op.add_column(
        "telegram_bot_config",
        sa.Column("bot_telegram_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("bot_first_name", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column(
            "webhook_status",
            sa.String(length=32),
            nullable=False,
            server_default="not_configured",
        ),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("webhook_configured_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("webhook_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("webhook_last_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("last_operation_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_bot_token_encrypted", BYTEA(), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_bot_telegram_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_bot_username", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_bot_first_name", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_webhook_secret_token", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_operation", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column("pending_started_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Все строки, существовавшие до этой миграции, — legacy-подключения.
    # Секрет мог быть сгенерирован, но setWebhook мог не выполняться или
    # webhook мог быть уже удалён в Telegram. Не выдаём его за настроенный:
    # сохраняем is_active/секрет/токен, но помечаем как непроверенный legacy.
    op.execute(
        "UPDATE telegram_bot_config SET webhook_status = 'legacy_unverified', "
        "webhook_configured_at = NULL, webhook_verified_at = NULL"
    )

    op.create_index(
        "uq_telegram_bot_config_bot_telegram_id",
        "telegram_bot_config",
        ["bot_telegram_id"],
        unique=True,
        postgresql_where=sa.text("bot_telegram_id IS NOT NULL"),
    )
    op.create_index(
        "uq_telegram_bot_config_pending_bot_telegram_id",
        "telegram_bot_config",
        ["pending_bot_telegram_id"],
        unique=True,
        postgresql_where=sa.text("pending_bot_telegram_id IS NOT NULL"),
    )

    op.drop_constraint(AGENT_FK, "telegram_bot_config", type_="foreignkey")
    op.create_foreign_key(
        AGENT_FK,
        "telegram_bot_config",
        "agent",
        ["agent_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # --- Дедупликация обновлений по реальному боту -----------------------
    op.add_column(
        "telegram_processed_update",
        sa.Column("telegram_bot_id", sa.BigInteger(), nullable=True),
    )
    op.execute(
        "UPDATE telegram_processed_update p SET telegram_bot_id = c.bot_telegram_id "
        "FROM telegram_bot_config c "
        "WHERE c.id = p.bot_id AND c.bot_telegram_id IS NOT NULL"
    )
    op.drop_constraint(OLD_PROCESSED_UQ, "telegram_processed_update", type_="unique")
    op.create_unique_constraint(
        NEW_PROCESSED_UQ,
        "telegram_processed_update",
        ["telegram_bot_id", "update_id"],
    )

    # --- Очередь снятия webhook старого/заменённого бота ------------------
    op.create_table(
        "telegram_webhook_removal",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("source_config_id", sa.Uuid(), nullable=True),
        sa.Column("bot_telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("bot_token_encrypted", BYTEA(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_telegram_webhook_removal_bot",
        "telegram_webhook_removal",
        ["bot_telegram_id"],
        unique=False,
    )
    op.create_index(
        "ix_telegram_webhook_removal_source_config",
        "telegram_webhook_removal",
        ["source_config_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_telegram_webhook_removal_source_config",
        table_name="telegram_webhook_removal",
    )
    op.drop_index(
        "ix_telegram_webhook_removal_bot", table_name="telegram_webhook_removal"
    )
    op.drop_table("telegram_webhook_removal")

    op.drop_constraint(NEW_PROCESSED_UQ, "telegram_processed_update", type_="unique")
    # Возвращаем старую область уникальности; при наличии дублей оставляем
    # одну строку на (bot_id, update_id), чтобы downgrade не падал.
    op.execute(
        "DELETE FROM telegram_processed_update a USING telegram_processed_update b "
        "WHERE a.bot_id = b.bot_id AND a.update_id = b.update_id "
        "AND a.ctid > b.ctid"
    )
    op.create_unique_constraint(
        OLD_PROCESSED_UQ,
        "telegram_processed_update",
        ["bot_id", "update_id"],
    )
    op.drop_column("telegram_processed_update", "telegram_bot_id")

    op.drop_constraint(AGENT_FK, "telegram_bot_config", type_="foreignkey")
    op.create_foreign_key(
        AGENT_FK, "telegram_bot_config", "agent", ["agent_id"], ["id"]
    )
    op.drop_index(
        "uq_telegram_bot_config_pending_bot_telegram_id",
        table_name="telegram_bot_config",
    )
    op.drop_index(
        "uq_telegram_bot_config_bot_telegram_id", table_name="telegram_bot_config"
    )
    op.drop_column("telegram_bot_config", "pending_started_at")
    op.drop_column("telegram_bot_config", "pending_operation")
    op.drop_column("telegram_bot_config", "pending_webhook_secret_token")
    op.drop_column("telegram_bot_config", "pending_bot_first_name")
    op.drop_column("telegram_bot_config", "pending_bot_username")
    op.drop_column("telegram_bot_config", "pending_bot_telegram_id")
    op.drop_column("telegram_bot_config", "pending_bot_token_encrypted")
    op.drop_column("telegram_bot_config", "last_operation_error")
    op.drop_column("telegram_bot_config", "webhook_last_error")
    op.drop_column("telegram_bot_config", "webhook_verified_at")
    op.drop_column("telegram_bot_config", "webhook_configured_at")
    op.drop_column("telegram_bot_config", "webhook_status")
    op.drop_column("telegram_bot_config", "verified_at")
    op.drop_column("telegram_bot_config", "bot_first_name")
    op.drop_column("telegram_bot_config", "bot_telegram_id")
