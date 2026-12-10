"""
Модели прайс-листа: товары, услуги и цены.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel


class Product(BaseModel):
    """Товар в прайс-листе."""

    __tablename__ = "product"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    __table_args__ = (
        UniqueConstraint("customer_id", "sku", name="uq_product_customer_sku"),
        Index("ix_product_customer_category", "customer_id", "category"),
    )

    price_items: Mapped[list["PriceItem"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
    )


class Service(BaseModel):
    """Услуга в прайс-листе."""

    __tablename__ = "service"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    duration_minutes: Mapped[Optional[int]] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("customer_id", "name", name="uq_service_customer_name"),
        Index("ix_service_customer_category", "customer_id", "category"),
    )

    price_items: Mapped[list["PriceItem"]] = relationship(
        back_populates="service",
        cascade="all, delete-orphan",
    )


class PriceItem(BaseModel):
    """Ценовая позиция для товара или услуги."""

    __tablename__ = "price_item"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("product.id", ondelete="CASCADE"), nullable=True, index=True
    )
    service_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("service.id", ondelete="CASCADE"), nullable=True, index=True
    )
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="RUB", server_default="'RUB'"
    )

    __table_args__ = (
        CheckConstraint(
            "(product_id IS NOT NULL AND service_id IS NULL) OR "
            "(product_id IS NULL AND service_id IS NOT NULL)",
            name="ck_price_item_product_or_service",
        ),
        Index("ix_price_item_customer_product", "customer_id", "product_id"),
        Index("ix_price_item_customer_service", "customer_id", "service_id"),
        # Одна цена на товар/услугу: бизнес-ключ для bulk upsert
        # (INSERT ... ON CONFLICT) и защита от гонок при параллельных импортах.
        Index(
            "uq_price_item_product",
            "product_id",
            unique=True,
            postgresql_where=text("product_id IS NOT NULL"),
        ),
        Index(
            "uq_price_item_service",
            "service_id",
            unique=True,
            postgresql_where=text("service_id IS NOT NULL"),
        ),
    )

    product: Mapped[Optional["Product"]] = relationship(back_populates="price_items")
    service: Mapped[Optional["Service"]] = relationship(back_populates="price_items")


class PriceImport(BaseModel):
    """Сессия импорта прайса из .xlsx: загрузка -> preview -> подтверждение.

    До подтверждения таблицы product/service/price_item не затрагиваются —
    здесь живёт только метаданные файла и результат валидации. Статус
    выполнения фоновой задачи хранится в background_task (``task_id``),
    а ``state`` фиксирует решение пользователя и итог записи.
    """

    __tablename__ = "price_import"

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("customer_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # None, если файл с ошибками: невалидный файл в хранилище не кладём.
    file_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    state: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="previewed",
        server_default=text("'previewed'"),
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    update_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    errors_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    ignored_columns: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    task_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "state IN ('previewed', 'confirmed', 'completed', 'failed')",
            name="ck_price_import_state",
        ),
        Index("ix_price_import_customer_created", "customer_id", "created_at"),
    )
