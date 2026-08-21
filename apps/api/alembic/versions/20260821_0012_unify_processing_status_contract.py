"""unify processing status contract: pending/processing/completed/failed

Revision ID: 0012
Revises: 0011
Create Date: 2026-08-21 00:00:00.000000
"""

from alembic import op
from sqlalchemy import text

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. NotificationLog: сначала снимаем старый CHECK, преобразуем данные,
    #    затем навешиваем новый CHECK с каноническими значениями.
    op.drop_constraint("ck_notification_log_status", "notification_log", type_="check")
    op.execute("UPDATE notification_log SET status='completed' WHERE status='sent'")

    op.create_check_constraint(
        "ck_notification_log_status",
        "notification_log",
        "status IN ('pending', 'completed', 'failed')",
    )

    # 2. KnowledgeDocument: преобразуем legacy-значения до добавления CHECK.
    op.execute("UPDATE knowledge_document SET status='completed' WHERE status='ready'")
    op.execute("UPDATE knowledge_document SET status='failed' WHERE status='error'")

    op.create_check_constraint(
        "ck_knowledge_document_status",
        "knowledge_document",
        "status IN ('pending', 'processing', 'completed', 'failed')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_knowledge_document_status", "knowledge_document", type_="check"
    )
    op.execute("UPDATE knowledge_document SET status='ready' WHERE status='completed'")
    op.execute("UPDATE knowledge_document SET status='error' WHERE status='failed'")

    op.drop_constraint("ck_notification_log_status", "notification_log", type_="check")
    op.execute("UPDATE notification_log SET status='sent' WHERE status='completed'")
    op.execute("UPDATE notification_log SET status='failed' WHERE status='error'")

    op.create_check_constraint(
        "ck_notification_log_status",
        "notification_log",
        "status IN ('pending', 'sent', 'failed')",
    )
