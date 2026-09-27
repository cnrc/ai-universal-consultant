"""create pipeline_outbox table for crash-safe document pipeline transitions

Revision ID: 0018
Revises: 0017
Create Date: 2026-09-28 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pipeline_outbox",
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("task_name", sa.String(length=100), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dedup_key", sa.String(length=200), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["customer_id", "document_id"],
            ["knowledge_document.customer_id", "knowledge_document.id"],
            name="fk_pipeline_outbox_customer_document",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedup_key", name="uq_pipeline_outbox_dedup_key"),
    )
    op.create_index(
        "ix_pipeline_outbox_customer_id", "pipeline_outbox", ["customer_id"]
    )
    op.create_index(
        "ix_pipeline_outbox_document_id", "pipeline_outbox", ["document_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_pipeline_outbox_document_id", table_name="pipeline_outbox")
    op.drop_index("ix_pipeline_outbox_customer_id", table_name="pipeline_outbox")
    op.drop_table("pipeline_outbox")
