"""Декларативная база и абстрактный миксин BaseModel."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    """Декларативная база SQLAlchemy — импортируется всеми ORM-моделями."""

    pass


class _TimestampMixin:
    """Для таблиц, где нужен updated_at."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class _CreatedAtMixin:
    """Для таблиц без updated_at."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class BaseModel(Base, _TimestampMixin):
    """
    Абстрактный миксин с общими колонками для ORM-моделей.

    Добавляет:
    - id: UUID PK (default=uuid4, server_default=gen_random_uuid())
    - created_at, updated_at: timestamps с таймзоной
    """

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class BaseModelNoUpdate(Base, _CreatedAtMixin):
    """
    Добавляет:
    - id: UUID PK (default=uuid4, server_default=gen_random_uuid())
    - created_at: timestamps с таймзоной
    """

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


# Все ORM-модели должны наследоваться от Base (напрямую или через BaseModel).
# Base.metadata содержит схему всех таблиц для Alembic autogenerate.
# Единственное место в app/db/, где разрешён импорт из app/models/.
from app.models import foundation as _foundation_models  # noqa: F401, E402
from app.models import phase2 as _phase2_models  # noqa: F401, E402
