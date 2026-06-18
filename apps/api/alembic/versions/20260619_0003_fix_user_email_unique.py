"""Замена составного (customer_id, email)
на уникальность по одному email для корректного логина.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-19
"""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_user_customer_email", "user", type_="unique")
    op.create_unique_constraint("uq_user_email", "user", ["email"])


def downgrade() -> None:
    op.drop_constraint("uq_user_email", "user", type_="unique")
    op.create_unique_constraint(
        "uq_user_customer_email", "user", ["customer_id", "email"]
    )
