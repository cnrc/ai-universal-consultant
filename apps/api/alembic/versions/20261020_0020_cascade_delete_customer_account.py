"""cascade delete for customer_account and its direct/indirect children

DELETE /customers/{id} is documented as "удаляет организацию и все
связанные данные", but nearly every FK pointing at customer_account was
left at the default ON DELETE NO ACTION — so deleting an organization
that has any agents, prices, dialogs, orders, etc. fails with a 500
(IntegrityError bubbling up as ForeignKeyViolation).

This sets ON DELETE CASCADE on:
- every table with its own customer_id -> customer_account FK (the vast
  majority of tenant-scoped tables already carry customer_id directly,
  per the tenant-isolation design in docs/architecture/tenant-isolation.md,
  so cascading each of those independently is enough for the whole graph
  to resolve in one statement — PostgreSQL checks NO ACTION/RESTRICT only
  once, after every cascade triggered by the same DELETE has run);
- the one exception, `telegram_processed_update`, which has no direct
  customer_id and only reaches customer_account through
  telegram_bot_config.bot_id — that FK is cascaded too, or deleting a bot
  config (itself cascaded from customer_id) would leave it orphaned.

`background_task` already had ON DELETE CASCADE and is left untouched.

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-20 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, constraint_name, fk_column, referenced_table)
_CASCADE_FKS: list[tuple[str, str, str, str]] = [
    ("agent", "agent_customer_id_fkey", "customer_id", "customer_account"),
    ("api_key", "api_key_customer_id_fkey", "customer_id", "customer_account"),
    (
        "api_key_domain",
        "api_key_domain_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    ("dialog", "dialog_customer_id_fkey", "customer_id", "customer_account"),
    (
        "dialog_message",
        "dialog_message_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "escalation_event",
        "escalation_event_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "knowledge_document",
        "knowledge_document_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    ("lead", "lead_customer_id_fkey", "customer_id", "customer_account"),
    (
        "llm_provider_config",
        "llm_provider_config_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "notification_log",
        "notification_log_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "notification_target",
        "notification_target_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "order_item",
        "order_item_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "preliminary_order",
        "preliminary_order_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    (
        "price_item",
        "price_item_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    ("product", "product_customer_id_fkey", "customer_id", "customer_account"),
    (
        "prompt_template",
        "prompt_template_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    ("service", "service_customer_id_fkey", "customer_id", "customer_account"),
    (
        "telegram_bot_config",
        "telegram_bot_config_customer_id_fkey",
        "customer_id",
        "customer_account",
    ),
    ("user", "user_customer_id_fkey", "customer_id", "customer_account"),
    # Единственная таблица без собственного customer_id в этой цепочке —
    # достаёт до организации только через telegram_bot_config.
    (
        "telegram_processed_update",
        "telegram_processed_update_bot_id_fkey",
        "bot_id",
        "telegram_bot_config",
    ),
]


def upgrade() -> None:
    for table, constraint, column, ref_table in _CASCADE_FKS:
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(
            constraint,
            table,
            ref_table,
            [column],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    for table, constraint, column, ref_table in reversed(_CASCADE_FKS):
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(
            constraint,
            table,
            ref_table,
            [column],
            ["id"],
        )
