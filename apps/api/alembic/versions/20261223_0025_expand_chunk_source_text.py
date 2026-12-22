"""Expand knowledge_chunk.source to TEXT on already migrated databases

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-23 00:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # На БД, где 0024 была применена до исправления типа source, колонка
    # осталась VARCHAR(500). Приводим её к Text без обрезки длинных URL.
    op.alter_column(
        "knowledge_chunk",
        "source",
        existing_type=sa.String(length=500),
        type_=sa.Text(),
        existing_nullable=True,
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "knowledge_chunk",
        "source",
        existing_type=sa.Text(),
        type_=sa.String(length=500),
        existing_nullable=True,
        nullable=True,
    )
