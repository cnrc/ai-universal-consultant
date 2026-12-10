"""price import sessions + unique price_item per product/service

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-04 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "price_import",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "state",
            sa.String(length=20),
            server_default=sa.text("'previewed'"),
            nullable=False,
        ),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("new_rows", sa.Integer(), nullable=False),
        sa.Column("update_rows", sa.Integer(), nullable=False),
        sa.Column("error_rows", sa.Integer(), nullable=False),
        sa.Column(
            "errors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "errors_truncated",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "ignored_columns",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "state IN ('previewed', 'confirmed', 'completed', 'failed')",
            name="ck_price_import_state",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customer_account.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_price_import_customer_id", "price_import", ["customer_id"])
    op.create_index(
        "ix_price_import_customer_created",
        "price_import",
        ["customer_id", "created_at"],
    )

    # Бизнес-ключ для bulk upsert цен: одна цена на товар / на услугу.
    # Сначала убираем возможные дубли (остаётся самая свежая запись), иначе
    # создание уникального индекса упадёт на уже испорченных данных.
    op.execute(
        """
        DELETE FROM price_item a USING price_item b
        WHERE a.product_id IS NOT NULL
          AND a.product_id = b.product_id
          AND (a.updated_at, a.id) < (b.updated_at, b.id)
        """
    )
    op.execute(
        """
        DELETE FROM price_item a USING price_item b
        WHERE a.service_id IS NOT NULL
          AND a.service_id = b.service_id
          AND (a.updated_at, a.id) < (b.updated_at, b.id)
        """
    )
    op.create_index(
        "uq_price_item_product",
        "price_item",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("product_id IS NOT NULL"),
    )
    op.create_index(
        "uq_price_item_service",
        "price_item",
        ["service_id"],
        unique=True,
        postgresql_where=sa.text("service_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_price_item_service", table_name="price_item")
    op.drop_index("uq_price_item_product", table_name="price_item")
    op.drop_index("ix_price_import_customer_created", table_name="price_import")
    op.drop_index("ix_price_import_customer_id", table_name="price_import")
    op.drop_table("price_import")
