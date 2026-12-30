"""Шифрование webhook-секретов Telegram в БД и таблица выбора эскалации

webhook_secret_token/pending_webhook_secret_token переводятся в шифртекст
AES-256-GCM (``enc:v1:...``) с расширением колонок до TEXT. Для выбранной
менеджером inline-кнопкой эскалации создаётся
telegram_manager_escalation_selection.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-30 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

from app.core.encrypted_column import (
    ENCRYPTED_TEXT_PREFIX,
    decrypt_text_at_rest,
    encrypt_text_at_rest,
)

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "telegram_bot_config",
        "webhook_secret_token",
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "telegram_bot_config",
        "pending_webhook_secret_token",
        type_=sa.Text(),
        existing_nullable=True,
    )

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, webhook_secret_token, pending_webhook_secret_token "
            "FROM telegram_bot_config "
            "WHERE webhook_secret_token IS NOT NULL "
            "   OR pending_webhook_secret_token IS NOT NULL"
        )
    ).fetchall()
    for row in rows:
        new_active = row.webhook_secret_token
        new_pending = row.pending_webhook_secret_token
        if new_active is not None and not new_active.startswith(ENCRYPTED_TEXT_PREFIX):
            new_active = encrypt_text_at_rest(new_active)
        if new_pending is not None and not new_pending.startswith(
            ENCRYPTED_TEXT_PREFIX
        ):
            new_pending = encrypt_text_at_rest(new_pending)
        bind.execute(
            sa.text(
                "UPDATE telegram_bot_config "
                "SET webhook_secret_token = :active, "
                "    pending_webhook_secret_token = :pending "
                "WHERE id = :id"
            ),
            {"active": new_active, "pending": new_pending, "id": row.id},
        )

    op.create_table(
        "telegram_manager_escalation_selection",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("bot_config_id", sa.Uuid(), nullable=False),
        sa.Column("manager_user_id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("escalation_id", sa.Uuid(), nullable=False),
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
            ["customer_id"], ["customer_account.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["bot_config_id"], ["telegram_bot_config.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["manager_user_id"], ["user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["escalation_id"], ["escalation_event.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "bot_config_id",
            "manager_user_id",
            "chat_id",
            name="uq_telegram_manager_selection_actor",
        ),
    )
    op.create_index(
        "ix_telegram_manager_selection_customer",
        "telegram_manager_escalation_selection",
        ["customer_id"],
        unique=False,
    )
    op.create_index(
        "ix_telegram_manager_selection_escalation",
        "telegram_manager_escalation_selection",
        ["escalation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_telegram_manager_selection_escalation",
        table_name="telegram_manager_escalation_selection",
    )
    op.drop_index(
        "ix_telegram_manager_selection_customer",
        table_name="telegram_manager_escalation_selection",
    )
    op.drop_table("telegram_manager_escalation_selection")

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, webhook_secret_token, pending_webhook_secret_token "
            "FROM telegram_bot_config "
            "WHERE webhook_secret_token IS NOT NULL "
            "   OR pending_webhook_secret_token IS NOT NULL"
        )
    ).fetchall()
    for row in rows:
        new_active = row.webhook_secret_token
        new_pending = row.pending_webhook_secret_token
        if new_active is not None and new_active.startswith(ENCRYPTED_TEXT_PREFIX):
            new_active = decrypt_text_at_rest(new_active)
        if new_pending is not None and new_pending.startswith(ENCRYPTED_TEXT_PREFIX):
            new_pending = decrypt_text_at_rest(new_pending)
        bind.execute(
            sa.text(
                "UPDATE telegram_bot_config "
                "SET webhook_secret_token = :active, "
                "    pending_webhook_secret_token = :pending "
                "WHERE id = :id"
            ),
            {"active": new_active, "pending": new_pending, "id": row.id},
        )

    op.alter_column(
        "telegram_bot_config",
        "pending_webhook_secret_token",
        type_=sa.String(length=64),
        existing_nullable=True,
    )
    op.alter_column(
        "telegram_bot_config",
        "webhook_secret_token",
        type_=sa.String(length=64),
        existing_nullable=True,
    )
