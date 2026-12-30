"""Доставка Telegram-обновлений, подтверждение секрета webhook и очередь cleanup

* webhook_secret_verified_at — отдельное подтверждение того, что setWebhook
  применил именно сохранённый секрет (getWebhookInfo возвращает только URL);
* состояние доставки входящего обновления (status/response_text/chat_id/
  claim_token/delivery_attempts/updated_at) — Telegram получает 200 только
  после фактической отправки ответа, повторная отправка привязана к
  сохранённому чату и fencing-токену захвата;
* индекс telegram_processed_update(bot_id) для FK и каскадного удаления;
* next_attempt_at в очереди снятия webhook для честного backoff.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-28 00:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

OLD_PROCESSED_INDEX = "ix_telegram_processed_update_bot_id"
REMOVAL_NEXT_ATTEMPT_INDEX = "ix_telegram_webhook_removal_next_attempt"


def upgrade() -> None:
    op.add_column(
        "telegram_bot_config",
        sa.Column(
            "webhook_secret_verified_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    # Не переносим webhook_verified_at в webhook_secret_verified_at: до 0027
    # статус configured выставлялся и по getWebhookInfo (только URL, без
    # подтверждения секрета), поэтому такой backfill дал бы ложное подтверждение.

    # Legacy-подключения игнорируются до переподключения через админку и не
    # должны занимать глобальный bot_telegram_id (даже если recovery успел
    # заполнить поле).
    op.drop_index(
        "uq_telegram_bot_config_bot_telegram_id", table_name="telegram_bot_config"
    )
    op.create_index(
        "uq_telegram_bot_config_bot_telegram_id",
        "telegram_bot_config",
        ["bot_telegram_id"],
        unique=True,
        postgresql_where=sa.text(
            "bot_telegram_id IS NOT NULL AND webhook_status <> 'legacy_unverified'"
        ),
    )

    op.add_column(
        "telegram_processed_update",
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="delivered",
        ),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("response_text", sa.Text(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column(
            "delivery_kind",
            sa.String(length=16),
            nullable=False,
            server_default="client",
        ),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("client_chat_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("manager_escalation_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("manager_dialog_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("manager_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column("claim_token", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column(
            "delivery_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "telegram_processed_update",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        OLD_PROCESSED_INDEX,
        "telegram_processed_update",
        ["bot_id"],
        unique=False,
    )

    op.add_column(
        "telegram_webhook_removal",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        REMOVAL_NEXT_ATTEMPT_INDEX,
        "telegram_webhook_removal",
        ["next_attempt_at"],
        unique=False,
    )


def downgrade() -> None:
    # До любых DDL: текущая схема допускает legacy + active с одинаковым
    # bot_telegram_id (индекс игнорирует legacy_unverified), а старый строгий
    # уникальный индекс — нет. Проверяем конфликт заранее и прерываем откат с
    # понятной диагностикой, не оставляя схему в промежуточном состоянии.
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            "SELECT bot_telegram_id, COUNT(*) AS cnt "
            "FROM telegram_bot_config "
            "WHERE bot_telegram_id IS NOT NULL "
            "GROUP BY bot_telegram_id "
            "HAVING COUNT(*) > 1 "
            "ORDER BY bot_telegram_id"
        )
    ).fetchall()
    if duplicates:
        conflicted_ids = ", ".join(str(row[0]) for row in duplicates)
        raise RuntimeError(
            "Нельзя откатить миграцию 0027: найдены дубли bot_telegram_id "
            f"({conflicted_ids}), которые допустимы текущей схемой (legacy + "
            "active), но не старым строгим уникальным индексом. Удалите или "
            "переподключите legacy-подключения с конфликтующими bot_telegram_id "
            "либо разведите id, затем повторите downgrade."
        )

    op.drop_index(REMOVAL_NEXT_ATTEMPT_INDEX, table_name="telegram_webhook_removal")
    op.drop_column("telegram_webhook_removal", "next_attempt_at")

    op.drop_index(OLD_PROCESSED_INDEX, table_name="telegram_processed_update")
    op.drop_column("telegram_processed_update", "updated_at")
    op.drop_column("telegram_processed_update", "delivery_attempts")
    op.drop_column("telegram_processed_update", "claim_token")
    op.drop_column("telegram_processed_update", "manager_user_id")
    op.drop_column("telegram_processed_update", "manager_dialog_id")
    op.drop_column("telegram_processed_update", "manager_escalation_id")
    op.drop_column("telegram_processed_update", "client_chat_id")
    op.drop_column("telegram_processed_update", "delivery_kind")
    op.drop_column("telegram_processed_update", "chat_id")
    op.drop_column("telegram_processed_update", "response_text")
    op.drop_column("telegram_processed_update", "status")

    op.drop_index(
        "uq_telegram_bot_config_bot_telegram_id", table_name="telegram_bot_config"
    )
    op.create_index(
        "uq_telegram_bot_config_bot_telegram_id",
        "telegram_bot_config",
        ["bot_telegram_id"],
        unique=True,
        postgresql_where=sa.text("bot_telegram_id IS NOT NULL"),
    )

    op.drop_column("telegram_bot_config", "webhook_secret_verified_at")
