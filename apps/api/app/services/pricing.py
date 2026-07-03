"""
Сервисы для работы с прайс-листом.
"""

from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.pricing import (
    ProductRepository,
    ServiceRepository,
    PriceItemRepository,
)


class PriceLookupService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.product_repo = ProductRepository(db)
        self.service_repo = ServiceRepository(db)
        self.price_repo = PriceItemRepository(db)

    async def get_product_price(self, customer_id: UUID, sku: str) -> Optional[dict]:
        product = await self.product_repo.get_by_sku(sku, customer_id)
        if not product:
            return None

        price_item = await self.price_repo.get_by_product(product.id, customer_id)
        if not price_item:
            return {
                "type": "product",
                "id": str(product.id),
                "sku": product.sku,
                "name": product.name,
                "description": product.description,
                "category": product.category,
                "unit": product.unit,
                "price": None,
                "currency": None,
            }

        return {
            "type": "product",
            "id": str(product.id),
            "sku": product.sku,
            "name": product.name,
            "description": product.description,
            "category": product.category,
            "unit": product.unit,
            "price": float(price_item.price),
            "currency": price_item.currency,
        }

    async def get_service_price(self, customer_id: UUID, name: str) -> Optional[dict]:
        service = await self.service_repo.get_by_name(name, customer_id)
        if not service:
            return None

        price_item = await self.price_repo.get_by_service(service.id, customer_id)
        if not price_item:
            return {
                "type": "service",
                "id": str(service.id),
                "name": service.name,
                "description": service.description,
                "category": service.category,
                "duration_minutes": service.duration_minutes,
                "price": None,
                "currency": None,
            }

        return {
            "type": "service",
            "id": str(service.id),
            "name": service.name,
            "description": service.description,
            "category": service.category,
            "duration_minutes": service.duration_minutes,
            "price": float(price_item.price),
            "currency": price_item.currency,
        }

    async def search_price(self, customer_id: UUID, query: str) -> Optional[dict]:
        product_price = await self.get_product_price(customer_id, query)
        if product_price:
            return product_price

        service_price = await self.get_service_price(customer_id, query)
        if service_price:
            return service_price

        return None

    async def get_full_pricelist(self, customer_id: UUID) -> dict:
        products = await self.product_repo.list_by_customer(customer_id, limit=1000)
        services = await self.service_repo.list_by_customer(customer_id, limit=1000)

        products_with_prices = []
        for product in products:
            price_item = await self.price_repo.get_by_product(product.id, customer_id)
            products_with_prices.append(
                {
                    "id": str(product.id),
                    "sku": product.sku,
                    "name": product.name,
                    "description": product.description,
                    "category": product.category,
                    "unit": product.unit,
                    "price": float(price_item.price) if price_item else None,
                    "currency": price_item.currency if price_item else None,
                }
            )

        services_with_prices = []
        for service in services:
            price_item = await self.price_repo.get_by_service(service.id, customer_id)
            services_with_prices.append(
                {
                    "id": str(service.id),
                    "name": service.name,
                    "description": service.description,
                    "category": service.category,
                    "duration_minutes": service.duration_minutes,
                    "price": float(price_item.price) if price_item else None,
                    "currency": price_item.currency if price_item else None,
                }
            )

        return {
            "products": products_with_prices,
            "services": services_with_prices,
        }
