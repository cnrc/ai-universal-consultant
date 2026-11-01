"""manager lifecycle: user status/profile/telegram state and user_invite table

- user: full_name, status (invited/active/disabled), telegram_username,
  telegram_link_status, telegram_linked_at; password_hash становится
  nullable (приглашённый сотрудник ещё не задал пароль);
- user: уникальность (customer_id, id) — цель составного FK из user_invite;
- user_invite: одноразовые приглашения, в БД только хэш токена.

Существующие пользователи получают status='active' (у всех есть пароль),
а те, у кого уже есть telegram_user_id, — telegram_link_status='linked'.

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-01 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("user", sa.Column("full_name", sa.String(255), nullable=True))
    op.add_column(
        "user",
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
    )
    op.add_column("user", sa.Column("telegram_username", sa.String(32), nullable=True))
    op.add_column(
        "user",
        sa.Column(
            "telegram_link_status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'unlinked'"),
        ),
    )
    op.add_column(
        "user",
        sa.Column("telegram_linked_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.alter_column("user", "password_hash", existing_type=sa.Text(), nullable=True)

    op.execute(
        "UPDATE \"user\" SET telegram_link_status = 'linked', "
        "telegram_linked_at = now() WHERE telegram_user_id IS NOT NULL"
    )

    op.create_check_constraint(
        "ck_user_status", "user", "status IN ('invited', 'active', 'disabled')"
    )
    op.create_check_constraint(
        "ck_user_telegram_link_status",
        "user",
        "telegram_link_status IN ('unlinked', 'pending', 'linked')",
    )
    op.create_check_constraint(
        "ck_user_active_has_password",
        "user",
        "status <> 'active' OR password_hash IS NOT NULL",
    )
    op.create_unique_constraint("uq_user_customer_id_id", "user", ["customer_id", "id"])

    op.create_table(
        "user_invite",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_user_invite_token_hash"),
        sa.ForeignKeyConstraint(
            ["customer_id", "user_id"],
            ["user.customer_id", "user.id"],
            name="fk_user_invite_customer_user",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["user.id"],
            name="user_invite_created_by_user_id_fkey",
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_user_invite_customer_user", "user_invite", ["customer_id", "user_id"]
    )
    op.create_index(
        "uq_user_invite_one_live_per_user",
        "user_invite",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("used_at IS NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("user_invite")

    op.drop_constraint("uq_user_customer_id_id", "user", type_="unique")
    op.drop_constraint("ck_user_active_has_password", "user", type_="check")
    op.drop_constraint("ck_user_telegram_link_status", "user", type_="check")
    op.drop_constraint("ck_user_status", "user", type_="check")

    # Пользователи без пароля (приглашённые) не могут существовать при
    # NOT NULL — они ещё ни разу не входили, поэтому удаляем их вместе с
    # зависимыми записями, иначе откат невозможен.
    op.execute('DELETE FROM "user" WHERE password_hash IS NULL')
    op.alter_column("user", "password_hash", existing_type=sa.Text(), nullable=False)

    op.drop_column("user", "telegram_linked_at")
    op.drop_column("user", "telegram_link_status")
    op.drop_column("user", "telegram_username")
    op.drop_column("user", "status")
    op.drop_column("user", "full_name")
