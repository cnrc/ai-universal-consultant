"""
Публичный API пакета app.db.

Все DB-примитивы импортируются отсюда. Не импортировать app.models.* здесь.
"""

from app.db.engine import engine
from app.db.session import SessionLocal, get_db
from app.db.base import Base, BaseModel, BaseModelNoUpdate
from pgvector.sqlalchemy import Vector

__all__ = [
    "engine",
    "SessionLocal",
    "get_db",
    "Base",
    "BaseModel",
    "BaseModelNoUpdate",
    "Vector",
]
