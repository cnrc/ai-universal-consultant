"""create orders tables

Revision ID: 0009
Revises: 0008
Create Date: 2026-07-15 21:07:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create preliminary_order table
    op.create_table(
        "preliminary_order",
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
        sa.Column("dialog_id", sa.UUID(), nullable=False),
        sa.Column("lead_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="RUB"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by_user_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'confirmed', 'cancelled')",
            name="ck_preliminary_order_status",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.ForeignKeyConstraint(
            ["dialog_id"],
            ["dialog.id"],
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["lead.id"],
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agent.id"],
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by_user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_preliminary_order_customer_dialog",
        "preliminary_order",
        ["customer_id", "dialog_id"],
    )
    op.create_index(
        "ix_preliminary_order_customer_id", "preliminary_order", ["customer_id"]
    )
    op.create_index(
        "ix_preliminary_order_customer_status",
        "preliminary_order",
        ["customer_id", "status"],
    )
    op.create_index("ix_preliminary_order_status", "preliminary_order", ["status"])

    # Create order_item table
    op.create_table(
        "order_item",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("product_id", sa.UUID(), nullable=True),
        sa.Column("service_id", sa.UUID(), nullable=True),
        sa.Column("item_type", sa.String(20), nullable=False),
        sa.Column("item_name", sa.String(255), nullable=False),
        sa.Column("sku", sa.String(100), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="RUB"),
        sa.CheckConstraint(
            "item_type IN ('product', 'service')", name="ck_order_item_type"
        ),
        sa.CheckConstraint(
            "(item_type = 'product' AND product_id IS NOT NULL AND service_id IS NULL) OR "
            "(item_type = 'service' AND service_id IS NOT NULL AND product_id IS NULL)",
            name="ck_order_item_product_or_service",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_order_item_quantity_positive"),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["preliminary_order.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["product.id"],
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["service.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_item_customer_id", "order_item", ["customer_id"])
    op.create_index(
        "ix_order_item_customer_order", "order_item", ["customer_id", "order_id"]
    )

    # Create escalation_event table
    op.create_table(
        "escalation_event",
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
        sa.Column("dialog_id", sa.UUID(), nullable=False),
        sa.Column("lead_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_user_id", sa.UUID(), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved', 'cancelled')",
            name="ck_escalation_event_status",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.ForeignKeyConstraint(
            ["dialog_id"],
            ["dialog.id"],
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["lead.id"],
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agent.id"],
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_escalation_event_customer_dialog",
        "escalation_event",
        ["customer_id", "dialog_id"],
    )
    op.create_index(
        "ix_escalation_event_customer_id", "escalation_event", ["customer_id"]
    )
    op.create_index(
        "ix_escalation_event_customer_status",
        "escalation_event",
        ["customer_id", "status"],
    )
    op.create_index("ix_escalation_event_status", "escalation_event", ["status"])

    # Create notification_target table
    op.create_table(
        "notification_target",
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
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("notification_type", sa.String(20), nullable=False),
        sa.Column("target_value", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("metadata", JSONB(), nullable=True),
        sa.CheckConstraint(
            "notification_type IN ('email', 'telegram', 'webhook')",
            name="ck_notification_target_type",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "notification_type",
            "target_value",
            name="uq_notification_target_customer_type_value",
        ),
    )
    op.create_index(
        "ix_notification_target_customer_active",
        "notification_target",
        ["customer_id", "is_active"],
    )
    op.create_index(
        "ix_notification_target_customer_id", "notification_target", ["customer_id"]
    )

    # Create notification_log table
    op.create_table(
        "notification_log",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("notification_target_id", sa.UUID(), nullable=True),
        sa.Column("escalation_event_id", sa.UUID(), nullable=True),
        sa.Column("preliminary_order_id", sa.UUID(), nullable=True),
        sa.Column("notification_type", sa.String(20), nullable=False),
        sa.Column("target_value", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "notification_type IN ('email', 'telegram', 'webhook')",
            name="ck_notification_log_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'failed')", name="ck_notification_log_status"
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer_account.id"],
        ),
        sa.ForeignKeyConstraint(
            ["notification_target_id"],
            ["notification_target.id"],
        ),
        sa.ForeignKeyConstraint(
            ["escalation_event_id"],
            ["escalation_event.id"],
        ),
        sa.ForeignKeyConstraint(
            ["preliminary_order_id"],
            ["preliminary_order.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_log_customer_escalation",
        "notification_log",
        ["customer_id", "escalation_event_id"],
    )
    op.create_index(
        "ix_notification_log_customer_id", "notification_log", ["customer_id"]
    )
    op.create_index(
        "ix_notification_log_customer_status",
        "notification_log",
        ["customer_id", "status"],
    )
    op.create_index("ix_notification_log_status", "notification_log", ["status"])


def downgrade() -> None:
    op.drop_table("notification_log")
    op.drop_table("notification_target")
    op.drop_table("escalation_event")
    op.drop_table("order_item")
    op.drop_table("preliminary_order")
