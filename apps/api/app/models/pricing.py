"""
Модели прайс-листа: товары, услуги и цены.
"""

from typing import Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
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
    )

    product: Mapped[Optional["Product"]] = relationship(back_populates="price_items")
    service: Mapped[Optional["Service"]] = relationship(back_populates="price_items")
