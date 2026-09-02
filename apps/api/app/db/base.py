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
    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class BaseModelNoUpdate(Base, _CreatedAtMixin):
    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


# Импорт всех моделей для регистрации в Base.metadata (Alembic autogenerate).
from app.models import foundation as _foundation_models  # noqa: F401, E402
from app.models import phase2 as _phase2_models  # noqa: F401, E402
from app.models import pricing as _pricing_models  # noqa: F401, E402
from app.models import chat as _chat_models  # noqa: F401, E402
from app.models import telegram as _telegram_models  # noqa: F401, E402
from app.models import orders as _orders_models  # noqa: F401, E402
from app.models import tasks as _tasks_models  # noqa: F401, E402
