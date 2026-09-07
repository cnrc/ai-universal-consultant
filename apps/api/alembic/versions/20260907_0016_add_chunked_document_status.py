"""Add 'chunked' status to knowledge_document CHECK constraint.

Revision ID: 0016
Revises: 0015
Create Date: 2026-09-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )
    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'chunked', 'embedding', 'indexing', 'ready', 'failed')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )
    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'embedding', 'indexing', 'ready', 'failed')",
    )
