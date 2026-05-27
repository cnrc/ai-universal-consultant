"""
Модель FoundationCheck — только для проверки data foundation.

Используется для тестирования подключения к БД, миграций и pgvector.
Не использовать в production-логике.
"""

from typing import Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String

from app.db.base import BaseModel


class FoundationCheck(BaseModel):
    """Верификационная модель. Таблица: foundation_check."""

    __tablename__ = "foundation_check"

    label: Mapped[str] = mapped_column(String(255), nullable=False)
    sample_embedding: Mapped[Optional[Vector]] = mapped_column(
        Vector(1536), nullable=True
    )
