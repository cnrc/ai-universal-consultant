"""Создание таблиц прайс-листа: товары, услуги, цены

Revision ID: 0006
Revises: 0005
Create Date: 2026-06-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _create_product()
    _create_service()
    _create_price_item()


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


def _create_product() -> None:
    op.create_table(
        "product",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("sku", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("unit", sa.String(50), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id", "sku", name="uq_product_customer_sku"),
    )
    op.create_index(
        "ix_product_customer_id",
        "product",
        ["customer_id"],
    )
    op.create_index(
        "ix_product_customer_category",
        "product",
        ["customer_id", "category"],
    )


def _create_service() -> None:
    op.create_table(
        "service",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id", "name", name="uq_service_customer_name"),
    )
    op.create_index(
        "ix_service_customer_id",
        "service",
        ["customer_id"],
    )
    op.create_index(
        "ix_service_customer_category",
        "service",
        ["customer_id", "category"],
    )


def _create_price_item() -> None:
    op.create_table(
        "price_item",
        _uuid_pk(),
        _fk("customer_id", "customer_account.id"),
        sa.Column(
            "product_id",
            sa.UUID(),
            sa.ForeignKey("product.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "service_id",
            sa.UUID(),
            sa.ForeignKey("service.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "currency",
            sa.String(3),
            nullable=False,
            server_default=sa.text("'RUB'"),
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "(product_id IS NOT NULL AND service_id IS NULL) OR "
            "(product_id IS NULL AND service_id IS NOT NULL)",
            name="ck_price_item_product_or_service",
        ),
    )
    op.create_index(
        "ix_price_item_customer_id",
        "price_item",
        ["customer_id"],
    )
    op.create_index(
        "ix_price_item_customer_product",
        "price_item",
        ["customer_id", "product_id"],
    )
    op.create_index(
        "ix_price_item_customer_service",
        "price_item",
        ["customer_id", "service_id"],
    )


def downgrade() -> None:
    op.drop_table("price_item")
    op.drop_table("service")
    op.drop_table("product")
