"""Expand knowledge_chunk.source to TEXT on already migrated databases

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-23 00:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_SOURCE_DOWNGRADE_LIMIT = 500
_DOWNGRADE_CHECK_SQL = sa.text(
    "SELECT 1 FROM knowledge_chunk " "WHERE length(source) > :limit LIMIT 1"
)


def _ensure_source_fits_varchar_on_downgrade() -> None:
    """Запретить небезопасное сужение source до VARCHAR(500) с длинными URL.

    ``downgrade()`` не должен ни падать на ALTER, ни молча обрезать данные.
    Если в таблице есть значения длиннее 500 символов, миграция прерывается до
    изменения схемы; оператор должен сократить/очистить такие значения либо
    остаться на версии 0025 (TEXT).
    """
    bind = op.get_bind()
    too_long = bind.execute(
        _DOWNGRADE_CHECK_SQL, {"limit": _SOURCE_DOWNGRADE_LIMIT}
    ).scalar()
    if too_long:
        raise RuntimeError(
            "Unsafe downgrade 0025 -> 0024: knowledge_chunk.source contains "
            f"value(s) longer than {_SOURCE_DOWNGRADE_LIMIT} characters. "
            "Narrowing TEXT to VARCHAR(500) would fail or truncate data; "
            "shorten/clear long source values before downgrading or stay on "
            "revision 0025."
        )


def upgrade() -> None:
    # На БД, где 0024 была применена до исправления типа source, колонка
    # осталась VARCHAR(500). Приводим её к Text без обрезки длинных URL.
    op.alter_column(
        "knowledge_chunk",
        "source",
        existing_type=sa.String(length=500),
        type_=sa.Text(),
        existing_nullable=True,
        nullable=True,
    )


def downgrade() -> None:
    _ensure_source_fits_varchar_on_downgrade()
    op.alter_column(
        "knowledge_chunk",
        "source",
        existing_type=sa.Text(),
        type_=sa.String(length=500),
        existing_nullable=True,
        nullable=True,
    )
