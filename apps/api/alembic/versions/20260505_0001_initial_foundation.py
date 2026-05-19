"""Начальная миграция: расширение pgvector и таблица foundation_check.

Revision ID: 0001
Revises:
Create Date: 2026-05-05
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Сначала включаем расширение, затем создаём таблицы
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "foundation_check",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("sample_embedding", Vector(1536), nullable=True),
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


def downgrade() -> None:
    # Расширение vector не удаляем — оно может использоваться другими таблицами
    op.drop_table("foundation_check")
