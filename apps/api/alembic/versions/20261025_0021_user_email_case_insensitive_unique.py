"""user.email: уникальность без учёта регистра

Вход ищет пользователя по lower(email), а прежний uq_user_email
регистрозависим: «User@company.com» и «user@company.com» могли существовать
как две записи, и выбор между ними при логине был произвольным.

- перед изменением проверяются существующие данные: если есть email,
  совпадающие без учёта регистра, миграция падает с понятным сообщением и
  ничего не меняет (такие дубли нужно разрешить вручную — решить, какую
  учётную запись оставить, мы за администратора это не делаем);
- uq_user_email_lower — уникальный индекс по lower(email);
- регистрозависимый uq_user_email удаляется: новый индекс строже и
  полностью его покрывает.

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-25 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DUPLICATES_QUERY = (
    'SELECT lower(email) AS email, count(*) AS cnt FROM "user" '
    "GROUP BY lower(email) HAVING count(*) > 1 ORDER BY lower(email)"
)


def upgrade() -> None:
    duplicates = op.get_bind().execute(sa.text(_DUPLICATES_QUERY)).fetchall()
    if duplicates:
        raise RuntimeError(
            f"Невозможно создать уникальный индекс по lower(email): найдено "
            f"групп email, совпадающих без учёта регистра: {len(duplicates)}. "
            "Разрешите дубли вручную (удалите или переименуйте лишние "
            "учётные записи) и повторите миграцию. Найти их можно запросом: "
            f"{_DUPLICATES_QUERY}"
        )

    op.create_index(
        "uq_user_email_lower",
        "user",
        [sa.text("lower(email)")],
        unique=True,
    )
    op.drop_constraint("uq_user_email", "user", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint("uq_user_email", "user", ["email"])
    op.drop_index("uq_user_email_lower", table_name="user")
