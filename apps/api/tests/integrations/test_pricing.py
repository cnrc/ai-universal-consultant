"""
Интеграционные тесты для прайс-листа.
"""

import pytest
from uuid import uuid4

from app.models.phase2 import CustomerAccount
from app.repositories.pricing import (
    ProductRepository,
    ServiceRepository,
    PriceItemRepository,
)


@pytest.mark.integration
class TestProductCRUD:
    """Тесты CRUD для товаров."""

    async def test_create_product(self, session_factory):
        """Тест создания товара."""
        async with session_factory() as session:
            # Создаем customer
            customer = CustomerAccount(
                name=f"Test Customer {uuid4().hex[:8]}",
                description="Test customer",
            )
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            repo = ProductRepository(session)
            product = await repo.create(
                customer_id=customer.id,
                sku="TEST-001",
                name="Test Product",
                description="Test description",
                category="Electronics",
                unit="pcs",
            )

            assert product.id is not None
            assert product.customer_id == customer.id
            assert product.sku == "TEST-001"
            assert product.name == "Test Product"

    async def test_get_product_by_sku(self, session_factory):
        """Тест получения товара по артикулу."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            repo = ProductRepository(session)
            created = await repo.create(
                customer_id=customer.id,
                sku="TEST-002",
                name="Another Product",
            )

            found = await repo.get_by_sku("TEST-002", customer.id)
            assert found is not None
            assert found.id == created.id

    async def test_upsert_product(self, session_factory):
        """Тест upsert товара."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            repo = ProductRepository(session)

            # Создаем через upsert
            product1 = await repo.upsert(
                customer_id=customer.id,
                sku="TEST-003",
                name="Original Name",
            )

            # Обновляем через upsert
            product2 = await repo.upsert(
                customer_id=customer.id,
                sku="TEST-003",
                name="Updated Name",
            )

            assert product1.id == product2.id
            assert product2.name == "Updated Name"

    async def test_tenant_isolation(self, session_factory):
        """Тест изоляции данных между клиентами."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Customer 1 {uuid4().hex[:8]}")
            another_customer = CustomerAccount(name=f"Customer 2 {uuid4().hex[:8]}")
            session.add(customer)
            session.add(another_customer)
            await session.commit()
            await session.refresh(customer)
            await session.refresh(another_customer)

            repo = ProductRepository(session)

            # Создаем товар для первого клиента
            product = await repo.create(
                customer_id=customer.id,
                sku="TENANT-001",
                name="Customer 1 Product",
            )

            # Пытаемся получить через второго клиента
            found = await repo.get_by_id(product.id, another_customer.id)
            assert found is None


@pytest.mark.integration
class TestServiceCRUD:
    """Тесты CRUD для услуг."""

    async def test_create_service(self, session_factory):
        """Тест создания услуги."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            repo = ServiceRepository(session)
            service = await repo.create(
                customer_id=customer.id,
                name="Consulting",
                description="Business consulting",
                duration_minutes=60,
            )

            assert service.id is not None
            assert service.name == "Consulting"
            assert service.duration_minutes == 60

    async def test_upsert_service(self, session_factory):
        """Тест upsert услуги."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            repo = ServiceRepository(session)

            service1 = await repo.upsert(
                customer_id=customer.id,
                name="Support",
                duration_minutes=30,
            )

            service2 = await repo.upsert(
                customer_id=customer.id,
                name="Support",
                duration_minutes=45,
            )

            assert service1.id == service2.id
            assert service2.duration_minutes == 45


@pytest.mark.integration
class TestPriceItemCRUD:
    """Тесты CRUD для цен."""

    async def test_create_price_for_product(self, session_factory):
        """Тест создания цены для товара."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            product_repo = ProductRepository(session)
            price_repo = PriceItemRepository(session)

            product = await product_repo.create(
                customer_id=customer.id,
                sku="PRICE-001",
                name="Product with Price",
            )

            price = await price_repo.create(
                customer_id=customer.id,
                product_id=product.id,
                price=99.99,
                currency="USD",
            )

            assert price.id is not None
            assert price.product_id == product.id
            assert price.service_id is None
            assert float(price.price) == 99.99

    async def test_create_price_for_service(self, session_factory):
        """Тест создания цены для услуги."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            service_repo = ServiceRepository(session)
            price_repo = PriceItemRepository(session)

            service = await service_repo.create(
                customer_id=customer.id,
                name="Service with Price",
            )

            price = await price_repo.create(
                customer_id=customer.id,
                service_id=service.id,
                price=150.00,
                currency="RUB",
            )

            assert price.id is not None
            assert price.service_id == service.id
            assert price.product_id is None

    async def test_cascade_delete(self, session_factory):
        """Тест каскадного удаления цены при удалении товара."""
        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            product_repo = ProductRepository(session)
            price_repo = PriceItemRepository(session)

            product = await product_repo.create(
                customer_id=customer.id,
                sku="CASCADE-001",
                name="Product",
            )

            price = await price_repo.create(
                customer_id=customer.id,
                product_id=product.id,
                price=100.00,
            )

            # Удаляем товар
            await product_repo.delete(product.id, customer.id)

            # Цена должна удалиться автоматически
            found_price = await price_repo.get_by_id(price.id, customer.id)
            assert found_price is None


@pytest.mark.integration
class TestPriceLookup:
    """Тесты поиска цен."""

    async def test_lookup_product_price(self, session_factory):
        """Тест поиска цены товара."""
        from app.services.pricing import PriceLookupService

        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            product_repo = ProductRepository(session)
            price_repo = PriceItemRepository(session)

            product = await product_repo.create(
                customer_id=customer.id,
                sku="LOOKUP-001",
                name="Test Product",
            )

            await price_repo.create(
                customer_id=customer.id,
                product_id=product.id,
                price=999.99,
                currency="RUB",
            )

            service = PriceLookupService(session)
            result = await service.get_product_price(customer.id, "LOOKUP-001")

            assert result is not None
            assert result["sku"] == "LOOKUP-001"
            assert result["price"] == 999.99
            assert result["currency"] == "RUB"

    async def test_full_pricelist(self, session_factory):
        """Тест получения полного прайс-листа."""
        from app.services.pricing import PriceLookupService

        async with session_factory() as session:
            customer = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
            session.add(customer)
            await session.commit()
            await session.refresh(customer)

            product_repo = ProductRepository(session)
            service_repo = ServiceRepository(session)
            price_repo = PriceItemRepository(session)

            # Создаем товар с ценой
            product = await product_repo.create(
                customer_id=customer.id,
                sku="FULL-001",
                name="Product",
            )
            await price_repo.create(
                customer_id=customer.id,
                product_id=product.id,
                price=100.00,
            )

            # Создаем услугу с ценой
            service = await service_repo.create(
                customer_id=customer.id,
                name="Service",
            )
            await price_repo.create(
                customer_id=customer.id,
                service_id=service.id,
                price=200.00,
            )

            lookup_service = PriceLookupService(session)
            pricelist = await lookup_service.get_full_pricelist(customer.id)

            assert "products" in pricelist
            assert "services" in pricelist
            assert len(pricelist["products"]) > 0
            assert len(pricelist["services"]) > 0
