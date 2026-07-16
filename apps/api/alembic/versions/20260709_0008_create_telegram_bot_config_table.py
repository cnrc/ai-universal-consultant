"""создание таблиц telegram_bot_config и telegram_processed_update

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-09 19:59:04.744332
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_bot_config",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("bot_token_encrypted", postgresql.BYTEA(), nullable=False),
        sa.Column("bot_username", sa.String(length=255), nullable=True),
        sa.Column("webhook_secret_token", sa.String(64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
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
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agent.id"],
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "agent_id",
            name="uq_telegram_bot_config_customer_agent",
        ),
    )
    op.create_index(
        "ix_telegram_bot_config_agent",
        "telegram_bot_config",
        ["agent_id"],
        unique=False,
    )
    op.create_index(
        "ix_telegram_bot_config_customer",
        "telegram_bot_config",
        ["customer_id"],
        unique=False,
    )
    op.create_table(
        "telegram_processed_update",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(),
            sa.ForeignKey("telegram_bot_config.id"),
            nullable=False,
        ),
        sa.Column("update_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "bot_id",
            "update_id",
            name="uq_telegram_processed_update",
        ),
    )


def downgrade() -> None:
    op.drop_table("telegram_processed_update")
    op.drop_index("ix_telegram_bot_config_customer", table_name="telegram_bot_config")
    op.drop_index("ix_telegram_bot_config_agent", table_name="telegram_bot_config")
    op.drop_table("telegram_bot_config")
