"""Add chunk origin metadata

Revision ID: 0024
Revises: 0023
Create Date: 2026-10-28 00:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("knowledge_chunk", sa.Column("page", sa.Integer(), nullable=True))
    op.add_column("knowledge_chunk", sa.Column("section", sa.Text(), nullable=True))
    op.add_column("knowledge_chunk", sa.Column("heading", sa.Text(), nullable=True))
    op.add_column(
        "knowledge_chunk", sa.Column("source", sa.String(length=500), nullable=True)
    )
    op.add_column(
        "knowledge_chunk", sa.Column("token_count", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("knowledge_chunk", "token_count")
    op.drop_column("knowledge_chunk", "source")
    op.drop_column("knowledge_chunk", "heading")
    op.drop_column("knowledge_chunk", "section")
    op.drop_column("knowledge_chunk", "page")
