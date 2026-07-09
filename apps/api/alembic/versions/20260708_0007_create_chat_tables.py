"""Создание таблиц чатов: lead, dialog, dialog_message

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-08
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _create_lead()
    _create_dialog()
    _create_dialog_message()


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


def _fk(col: str, target: str) -> sa.Column:
    return sa.Column(
        col,
        sa.UUID(),
        sa.ForeignKey(target),
        nullable=False,
    )


def _create_lead() -> None:
    op.create_table(
        "lead",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("platform", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "platform",
            "external_id",
            name="uq_lead_customer_platform_external_id",
        ),
    )
    op.create_index("ix_lead_customer_id", "lead", ["customer_id"])
    op.create_index("ix_lead_customer_platform", "lead", ["customer_id", "platform"])


def _create_dialog() -> None:
    op.create_table(
        "dialog",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        _fk("agent_id", "agent.id"),
        _fk("lead_id", "lead.id"),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column("platform", sa.String(50), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dialog_customer_id", "dialog", ["customer_id"])
    op.create_index("ix_dialog_agent_id", "dialog", ["agent_id"])
    op.create_index("ix_dialog_lead_id", "dialog", ["lead_id"])
    op.create_index(
        "ix_dialog_customer_agent_lead_status",
        "dialog",
        ["customer_id", "agent_id", "lead_id", "status"],
    )
    op.create_index(
        "ix_dialog_customer_status",
        "dialog",
        ["customer_id", "status"],
    )


def _create_dialog_message() -> None:
    op.create_table(
        "dialog_message",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        _fk("dialog_id", "dialog.id"),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("message_metadata", JSONB, nullable=True),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_dialog_message_role",
        ),
    )
    op.create_index("ix_dialog_message_customer_id", "dialog_message", ["customer_id"])
    op.create_index("ix_dialog_message_dialog_id", "dialog_message", ["dialog_id"])
    op.create_index(
        "ix_dialog_message_customer_dialog",
        "dialog_message",
        ["customer_id", "dialog_id"],
    )
    op.create_index(
        "ix_dialog_message_customer_dialog_created",
        "dialog_message",
        ["customer_id", "dialog_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("dialog_message")
    op.drop_table("dialog")
    op.drop_table("lead")
