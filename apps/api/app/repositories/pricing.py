"""
Репозитории для работы с прайс-листом.
"""

from typing import Optional
from uuid import UUID

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.pricing import Product, Service, PriceItem


class ProductRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, customer_id: UUID, **data) -> Product:
        product = Product(customer_id=customer_id, **data)
        self.db.add(product)
        await self.db.commit()
        await self.db.refresh(product)
        return product

    async def get_by_id(self, product_id: UUID, customer_id: UUID) -> Optional[Product]:
        result = await self.db.execute(
            select(Product)
            .where(Product.id == product_id, Product.customer_id == customer_id)
            .options(selectinload(Product.price_items))
        )
        return result.scalars().first()

    async def get_by_sku(self, sku: str, customer_id: UUID) -> Optional[Product]:
        result = await self.db.execute(
            select(Product).where(
                Product.sku == sku, Product.customer_id == customer_id
            )
        )
        return result.scalars().first()

    async def list_by_customer(
        self,
        customer_id: UUID,
        skip: int = 0,
        limit: int = 100,
        category: Optional[str] = None,
    ) -> list[Product]:
        query = select(Product).where(Product.customer_id == customer_id)
        if category:
            query = query.where(Product.category == category)
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update(
        self, product_id: UUID, customer_id: UUID, **data
    ) -> Optional[Product]:
        await self.db.execute(
            update(Product)
            .where(Product.id == product_id, Product.customer_id == customer_id)
            .values(**data)
        )
        await self.db.commit()
        return await self.get_by_id(product_id, customer_id)

    async def delete(self, product_id: UUID, customer_id: UUID) -> bool:
        result = await self.db.execute(
            delete(Product).where(
                Product.id == product_id, Product.customer_id == customer_id
            )
        )
        await self.db.commit()
        return result.rowcount > 0

    async def upsert(self, customer_id: UUID, sku: str, **data) -> Product:
        existing = await self.get_by_sku(sku, customer_id)
        if existing:
            result = await self.update(existing.id, customer_id, **data)
            assert result is not None
            return result
        return await self.create(customer_id=customer_id, sku=sku, **data)

    async def get_active_price(
        self, product_id: UUID, customer_id: UUID
    ) -> Optional[PriceItem]:
        """Получить активную цену для продукта."""
        result = await self.db.execute(
            select(PriceItem).where(
                PriceItem.product_id == product_id,
                PriceItem.customer_id == customer_id,
            )
        )
        return result.scalars().first()


class ServiceRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, customer_id: UUID, **data) -> Service:
        service = Service(customer_id=customer_id, **data)
        self.db.add(service)
        await self.db.commit()
        await self.db.refresh(service)
        return service

    async def get_by_id(self, service_id: UUID, customer_id: UUID) -> Optional[Service]:
        result = await self.db.execute(
            select(Service)
            .where(Service.id == service_id, Service.customer_id == customer_id)
            .options(selectinload(Service.price_items))
        )
        return result.scalars().first()

    async def get_by_name(self, name: str, customer_id: UUID) -> Optional[Service]:
        result = await self.db.execute(
            select(Service).where(
                Service.name == name, Service.customer_id == customer_id
            )
        )
        return result.scalars().first()

    async def list_by_customer(
        self,
        customer_id: UUID,
        skip: int = 0,
        limit: int = 100,
        category: Optional[str] = None,
    ) -> list[Service]:
        query = select(Service).where(Service.customer_id == customer_id)
        if category:
            query = query.where(Service.category == category)
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update(
        self, service_id: UUID, customer_id: UUID, **data
    ) -> Optional[Service]:
        await self.db.execute(
            update(Service)
            .where(Service.id == service_id, Service.customer_id == customer_id)
            .values(**data)
        )
        await self.db.commit()
        return await self.get_by_id(service_id, customer_id)

    async def delete(self, service_id: UUID, customer_id: UUID) -> bool:
        result = await self.db.execute(
            delete(Service).where(
                Service.id == service_id, Service.customer_id == customer_id
            )
        )
        await self.db.commit()
        return result.rowcount > 0

    async def upsert(self, customer_id: UUID, name: str, **data) -> Service:
        existing = await self.get_by_name(name, customer_id)
        if existing:
            result = await self.update(existing.id, customer_id, **data)
            assert result is not None
            return result
        return await self.create(customer_id=customer_id, name=name, **data)

    async def get_active_price(
        self, service_id: UUID, customer_id: UUID
    ) -> Optional[PriceItem]:
        """Получить активную цену для услуги."""
        result = await self.db.execute(
            select(PriceItem).where(
                PriceItem.service_id == service_id,
                PriceItem.customer_id == customer_id,
            )
        )
        return result.scalars().first()


class PriceItemRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, customer_id: UUID, **data) -> PriceItem:
        price_item = PriceItem(customer_id=customer_id, **data)
        self.db.add(price_item)
        await self.db.commit()
        await self.db.refresh(price_item)
        return price_item

    async def get_by_id(
        self, price_item_id: UUID, customer_id: UUID
    ) -> Optional[PriceItem]:
        result = await self.db.execute(
            select(PriceItem)
            .where(PriceItem.id == price_item_id, PriceItem.customer_id == customer_id)
            .options(selectinload(PriceItem.product), selectinload(PriceItem.service))
        )
        return result.scalars().first()

    async def get_by_product(
        self, product_id: UUID, customer_id: UUID
    ) -> Optional[PriceItem]:
        result = await self.db.execute(
            select(PriceItem).where(
                PriceItem.product_id == product_id,
                PriceItem.customer_id == customer_id,
            )
        )
        return result.scalars().first()

    async def get_by_service(
        self, service_id: UUID, customer_id: UUID
    ) -> Optional[PriceItem]:
        result = await self.db.execute(
            select(PriceItem).where(
                PriceItem.service_id == service_id,
                PriceItem.customer_id == customer_id,
            )
        )
        return result.scalars().first()

    async def list_by_customer(
        self, customer_id: UUID, skip: int = 0, limit: int = 100
    ) -> list[PriceItem]:
        result = await self.db.execute(
            select(PriceItem)
            .where(PriceItem.customer_id == customer_id)
            .options(selectinload(PriceItem.product), selectinload(PriceItem.service))
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def update(
        self, price_item_id: UUID, customer_id: UUID, **data
    ) -> Optional[PriceItem]:
        await self.db.execute(
            update(PriceItem)
            .where(PriceItem.id == price_item_id, PriceItem.customer_id == customer_id)
            .values(**data)
        )
        await self.db.commit()
        return await self.get_by_id(price_item_id, customer_id)

    async def delete(self, price_item_id: UUID, customer_id: UUID) -> bool:
        result = await self.db.execute(
            delete(PriceItem).where(
                PriceItem.id == price_item_id, PriceItem.customer_id == customer_id
            )
        )
        await self.db.commit()
        return result.rowcount > 0
