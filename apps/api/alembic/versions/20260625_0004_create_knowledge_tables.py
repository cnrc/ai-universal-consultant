"""База знаний: документы и чанки (RAG).

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-25
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        sa.UUID(),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _ts(col: str) -> sa.Column:
    return sa.Column(
        col,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "knowledge_document",
        _uuid_pk(),
        sa.Column(
            "customer_id",
            sa.UUID(),
            sa.ForeignKey("customer_account.id"),
            nullable=False,
        ),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(50),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "file_name",
            name="uk_knowledge_document_customer_file_name",
        ),
        sa.UniqueConstraint(
            "customer_id",
            "file_path",
            name="uk_knowledge_document_customer_file_path",
        ),
        sa.UniqueConstraint(
            "customer_id",
            "id",
            name="uk_knowledge_document_customer_identity",
        ),
    )
    op.create_index(
        "ix_knowledge_document_customer_id",
        "knowledge_document",
        ["customer_id"],
    )

    op.create_table(
        "knowledge_chunk",
        _uuid_pk(),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["customer_id", "document_id"],
            ["knowledge_document.customer_id", "knowledge_document.id"],
            name="fk_knowledge_chunk_customer_document",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_knowledge_chunk_customer_id",
        "knowledge_chunk",
        ["customer_id"],
    )
    op.create_index(
        "uq_knowledge_chunk_customer_doc_chunk",
        "knowledge_chunk",
        ["customer_id", "document_id", "chunk_index"],
        unique=True,
    )
    op.create_index(
        "ix_knowledge_chunk_customer_document_id",
        "knowledge_chunk",
        ["customer_id", "document_id"],
    )
    op.create_index(
        "idx_knowledge_chunk_embedding_hnsw",
        "knowledge_chunk",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("idx_knowledge_chunk_embedding_hnsw", table_name="knowledge_chunk")
    op.drop_index(
        "ix_knowledge_chunk_customer_document_id", table_name="knowledge_chunk"
    )
    op.drop_index("uq_knowledge_chunk_customer_doc_chunk", table_name="knowledge_chunk")
    op.drop_index("ix_knowledge_chunk_customer_id", table_name="knowledge_chunk")
    op.drop_table("knowledge_chunk")
    op.drop_index("ix_knowledge_document_customer_id", table_name="knowledge_document")
    op.drop_table("knowledge_document")
