"""add public_id to api_key

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-01 22:49:42.342802
"""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "api_key", sa.Column("public_id", sa.String(length=32), nullable=True)
    )
    op.execute(
        "UPDATE api_key SET public_id = replace(gen_random_uuid()::text, '-', '') WHERE public_id IS NULL"
    )
    op.alter_column("api_key", "public_id", nullable=False)
    op.create_index(op.f("ix_api_key_public_id"), "api_key", ["public_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_api_key_public_id"), table_name="api_key")
    op.drop_column("api_key", "public_id")
