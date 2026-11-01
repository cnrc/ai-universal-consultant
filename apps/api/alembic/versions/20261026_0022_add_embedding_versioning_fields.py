"""Add embedding/versioning fields

Revision ID: 0022
Revises: 0021
Create Date: 2026-10-04 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

BACKFILL_ACTIVE_DOCUMENT_VERSION_SQL = (
    "UPDATE knowledge_document "
    "SET active_document_version = 1 "
    "WHERE status = 'ready' AND active_document_version IS NULL"
)

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_document",
        sa.Column("content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("embedding_provider", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("embedding_model", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("embedding_version", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("chunking_version", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column(
            "document_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column(
        "knowledge_document",
        sa.Column(
            "active_document_version",
            sa.Integer(),
            nullable=True,
        ),
    )
    op.execute(BACKFILL_ACTIVE_DOCUMENT_VERSION_SQL)
    op.create_index(
        op.f("ix_knowledge_document_content_hash"),
        "knowledge_document",
        ["content_hash"],
        unique=False,
    )

    op.add_column(
        "knowledge_chunk",
        sa.Column("embedding_version", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "knowledge_chunk",
        sa.Column(
            "document_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )


def downgrade() -> None:
    op.drop_column("knowledge_chunk", "document_version")
    op.drop_column("knowledge_chunk", "embedding_version")

    op.drop_index(
        op.f("ix_knowledge_document_content_hash"), table_name="knowledge_document"
    )
    op.drop_column("knowledge_document", "active_document_version")
    op.drop_column("knowledge_document", "document_version")
    op.drop_column("knowledge_document", "chunking_version")
    op.drop_column("knowledge_document", "embedding_version")
    op.drop_column("knowledge_document", "embedding_model")
    op.drop_column("knowledge_document", "embedding_provider")
    op.drop_column("knowledge_document", "content_hash")
