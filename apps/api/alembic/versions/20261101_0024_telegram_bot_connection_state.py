"""Состояние подключения Telegram-бота через админ-панель

Добавляет данные бота из getMe (bot_telegram_id, bot_first_name, verified_at),
состояние webhook (webhook_status, webhook_configured_at, webhook_last_error),
уникальность бота и ON DELETE CASCADE для agent_id (иначе удаление агента с
подключённым ботом падало бы на FK).

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-01 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

AGENT_FK = "telegram_bot_config_agent_id_fkey"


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
        sa.Column("webhook_last_error", sa.Text(), nullable=True),
    )

    # Боты, созданные seed-скриптом/вручную: если webhook уже регистрировался
    # (есть секрет), считаем его настроенным.
    op.execute(
        "UPDATE telegram_bot_config SET webhook_status = 'configured' "
        "WHERE webhook_secret_token IS NOT NULL"
    )

    op.create_index(
        "uq_telegram_bot_config_bot_telegram_id",
        "telegram_bot_config",
        ["bot_telegram_id"],
        unique=True,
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


def downgrade() -> None:
    op.drop_constraint(AGENT_FK, "telegram_bot_config", type_="foreignkey")
    op.create_foreign_key(
        AGENT_FK, "telegram_bot_config", "agent", ["agent_id"], ["id"]
    )
    op.drop_index(
        "uq_telegram_bot_config_bot_telegram_id", table_name="telegram_bot_config"
    )
    op.drop_column("telegram_bot_config", "webhook_last_error")
    op.drop_column("telegram_bot_config", "webhook_configured_at")
    op.drop_column("telegram_bot_config", "webhook_status")
    op.drop_column("telegram_bot_config", "verified_at")
    op.drop_column("telegram_bot_config", "bot_first_name")
    op.drop_column("telegram_bot_config", "bot_telegram_id")
