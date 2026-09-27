"""Add document pipeline fields and granular status stages.

Revision ID: 0015
Revises: 0014
Create Date: 2026-09-05
"""

from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- 1. Добавить новые колонки ---
    op.add_column(
        "knowledge_document",
        sa.Column(
            "progress", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "knowledge_document",
        sa.Column(
            "chunk_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "knowledge_document",
        sa.Column(
            "embedded_chunk_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("parsed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("error_code", sa.String(50), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.add_column(
        "knowledge_document",
        sa.Column("parsed_artifact_path", sa.Text(), nullable=True),
    )

    # --- 2. Меняем server_default, чтобы новые INSERT-ы были валидны ---
    op.alter_column(
        "knowledge_document",
        "status",
        existing_type=sa.String(),
        server_default="uploaded",
        existing_nullable=False,
    )

    # --- 3. Снять старый CHECK constraint ДО UPDATE ---
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )

    # --- 4. Маппинг старых статусов на новые (теперь constraint не мешает) ---
    op.execute(
        "UPDATE knowledge_document SET status = 'uploaded' WHERE status = 'pending'"
    )
    op.execute(
        "UPDATE knowledge_document SET status = 'uploaded' WHERE status = 'processing'"
    )
    op.execute(
        "UPDATE knowledge_document SET status = 'ready' WHERE status = 'completed'"
    )
    # 'failed' остаётся как есть

    # --- 5. Создать новые CHECK constraints ---
    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('uploaded', 'parsing', 'parsed', 'chunking', 'embedding', 'indexing', 'ready', 'failed')",
    )
    op.create_check_constraint(
        "ck_knowledge_document_progress",
        "knowledge_document",
        "progress BETWEEN 0 AND 100",
    )


def downgrade() -> None:
    # --- 1. Снимаем новые CHECK-и (status и progress), чтобы промежуточные
    #        значения вроде 'parsing'/'ready' были валидны на время UPDATE ---
    op.drop_constraint(
        "ck_knowledge_document_progress", "knowledge_document", type_="check"
    )
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )

    # --- 2. Обратный маппинг статусов (до создания старого CHECK!) ---
    op.execute(
        "UPDATE knowledge_document SET status = 'pending' WHERE status = 'uploaded'"
    )
    op.execute(
        "UPDATE knowledge_document SET status = 'completed' WHERE status = 'ready'"
    )
    op.execute(
        "UPDATE knowledge_document SET status = 'processing' "
        "WHERE status IN ('parsing', 'parsed', 'chunking', 'embedding', 'indexing')"
    )

    # --- 3. Теперь данные содержат только старые значения —
    #        можно безопасно создать старый CHECK ---
    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('pending', 'processing', 'completed', 'failed')",
    )

    # --- 4. Возвращаем server_default='pending' ---
    op.alter_column(
        "knowledge_document",
        "status",
        existing_type=sa.String(),
        server_default="pending",
        existing_nullable=False,
    )

    # --- 5. Удаляем новые колонки ---
    op.drop_column("knowledge_document", "parsed_artifact_path")
    op.drop_column("knowledge_document", "error_message")
    op.drop_column("knowledge_document", "error_code")
    op.drop_column("knowledge_document", "parsed_at")
    op.drop_column("knowledge_document", "finished_at")
    op.drop_column("knowledge_document", "started_at")
    op.drop_column("knowledge_document", "embedded_chunk_count")
    op.drop_column("knowledge_document", "chunk_count")
    op.drop_column("knowledge_document", "progress")
