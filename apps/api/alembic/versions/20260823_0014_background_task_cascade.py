"""add ON DELETE CASCADE to background_task.customer_id foreign key

Revision ID: 0014
Revises: 0013
Create Date: 2026-08-23 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "background_task_customer_id_fkey", "background_task", type_="foreignkey"
    )
    op.create_foreign_key(
        "background_task_customer_id_fkey",
        "background_task",
        "customer_account",
        ["customer_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "background_task_customer_id_fkey", "background_task", type_="foreignkey"
    )
    op.create_foreign_key(
        "background_task_customer_id_fkey",
        "background_task",
        "customer_account",
        ["customer_id"],
        ["id"],
    )
