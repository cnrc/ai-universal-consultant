"""Декларативная база и абстрактный миксин BaseModel."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    """Декларативная база SQLAlchemy — импортируется всеми ORM-моделями."""

    pass


class BaseModel(Base):
    """
    Абстрактный миксин с общими колонками для всех ORM-моделей.

    Каждая конкретная модель автоматически получает:
    - id: UUID PK (default=uuid4, server_default=gen_random_uuid())
    - created_at: timestamp с таймзоной, устанавливается при INSERT
    - updated_at: timestamp с таймзоной, обновляется при каждом UPDATE
    """

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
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


# Все ORM-модели должны наследоваться от Base (напрямую или через BaseModel).
# Base.metadata содержит схему всех таблиц для Alembic autogenerate.
# Единственное место в app/db/, где разрешён импорт из app/models/.
from app.models import foundation as _foundation_models  # noqa: F401, E402
