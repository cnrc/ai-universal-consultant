"""Add parser_version to knowledge_document for parsed-artifact reuse gating.

Revision ID: 0017
Revises: 0016
Create Date: 2026-09-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_document",
        sa.Column("parser_version", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("knowledge_document", "parser_version")
