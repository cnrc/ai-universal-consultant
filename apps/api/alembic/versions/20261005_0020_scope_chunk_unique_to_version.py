"""Scope knowledge_chunk uniqueness by document version

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-05 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


OLD_INDEX = "uq_knowledge_chunk_customer_doc_chunk"
NEW_INDEX = "uq_knowledge_chunk_customer_doc_version_chunk"


def upgrade() -> None:
    op.drop_index(OLD_INDEX, table_name="knowledge_chunk")
    op.create_index(
        NEW_INDEX,
        "knowledge_chunk",
        ["customer_id", "document_id", "document_version", "chunk_index"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(NEW_INDEX, table_name="knowledge_chunk")
    op.execute(
        """
        DELETE FROM knowledge_chunk a USING knowledge_chunk b
        WHERE a.customer_id = b.customer_id
          AND a.document_id = b.document_id
          AND a.chunk_index = b.chunk_index
          AND a.document_version < b.document_version
        """
    )
    op.create_index(
        OLD_INDEX,
        "knowledge_chunk",
        ["customer_id", "document_id", "chunk_index"],
        unique=True,
    )
