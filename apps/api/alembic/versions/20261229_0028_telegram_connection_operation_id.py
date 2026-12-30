"""Идентификатор операции подключения Telegram-бота

Хранит клиентский operation_id последней подтверждённой операции и pending
намерения. Нужен, чтобы после timeout фронтенд мог отличить применение своей
операции от параллельного переподключения того же бота другим администратором.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-29 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "telegram_bot_config",
        sa.Column("connection_operation_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "telegram_bot_config",
        sa.Column(
            "pending_connection_operation_id", sa.String(length=64), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("telegram_bot_config", "pending_connection_operation_id")
    op.drop_column("telegram_bot_config", "connection_operation_id")
