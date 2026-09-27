"""Add 'chunked' & 'embedded' statuses to knowledge_document CHECK constraint.

Revision ID: 0016
Revises: 0015
Create Date: 2026-09-07
"""

from alembic import op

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
        "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'chunked', 'embedding', 'embedded', 'indexing', 'ready', 'failed')",
    )


def downgrade() -> None:
    # --- 1. Сначала приводим данные в соответствие со старым constraint ---
    op.execute(
        "UPDATE knowledge_document SET status = 'chunking' WHERE status = 'chunked'"
    )
    op.execute(
        "UPDATE knowledge_document SET status = 'embedding' WHERE status = 'embedded'"
    )

    # --- 2. Теперь можно безопасно менять constraint ---
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )
    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'embedding', 'indexing', 'ready', 'failed')",
    )
