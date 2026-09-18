"""Cross-tenant изоляция на реальных данных (не mock БД).

В отличие от tests/unit/test_capabilities.py::TestCustomerIdCannotBeSpoofed
(мокает AsyncSession.execute — проверяет только wiring зависимостей и
аргументы, с которыми создаётся сервис), эти тесты создают ДВЕ реальные
организации с реально сохранёнными строками в тестовом Postgres и проверяют
через настоящий HTTP-запрос, что Manager одной организации не может ни
прочитать, ни изменить, ни удалить данные другой — с подтверждением по
факту (повторным чтением из БД), а не только по коду ответа.

Домен для проверки — pricing (PriceItem), т.к. pricing.read/pricing.write
входят в базовые capabilities Manager по умолчанию (см.
app.core.capabilities). Это отделяет сигнал "заблокировано из-за tenant
isolation" от сигнала "заблокировано из-за отсутствия capability" —
если бы использовались Agents/Prompts, 403 мог бы означать что угодно.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.dependencies import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.phase2 import CustomerAccount, User
from app.models.pricing import PriceItem, Service

pytestmark = pytest.mark.integration


@pytest.fixture
def client_with_real_db(integration_session_factory: async_sessionmaker):
    """TestClient, у которого get_db() отдаёт реальную сессию к тестовой
    БД через NullPool-engine (integration_session_factory), а не через
    глобальный SessionLocal приложения.

    Так делаем намеренно, а не переиспользуем общую fixture `client` из
    tests/conftest.py: та использует настоящий процесс-синглтон
    app.db.engine, и при пересоздании TestClient в разных тестах пул
    соединений может держать соединение, привязанное к уже закрытому
    event loop — ровно та проблема, что уже ловилась на Windows (см.
    tests/unit/test_capabilities.py, git history). NullPool этого не
    допускает в принципе: каждое соединение открывается и закрывается
    заново, не переживая границу теста.
    """

    async def _override_get_db():
        async with integration_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    mock_conn = AsyncMock()
    mock_conn.execute = AsyncMock(return_value=None)
    mock_engine = MagicMock()
    mock_engine.connect = MagicMock(
        return_value=AsyncMock(
            __aenter__=AsyncMock(return_value=mock_conn),
            __aexit__=AsyncMock(return_value=False),
        )
    )
    mock_engine.dispose = AsyncMock()

    with patch("app.db.engine", mock_engine):
        with TestClient(app) as test_client:
            yield test_client

    app.dependency_overrides.pop(get_db, None)


def _headers_for(user: User) -> dict:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
class TestCrossTenantIsolationWithPersistedData:
    """Manager tenant A против реально сохранённых данных tenant B."""

    async def _seed_two_tenants(self, session_factory):
        """Создаёт 2 организации, менеджера в каждой и по одной цене.

        Возвращает словарь с id/объектами, нужными тестам.
        """
        tenant_a = CustomerAccount(id=uuid4(), name=f"Tenant A {uuid4()}")
        tenant_b = CustomerAccount(id=uuid4(), name=f"Tenant B {uuid4()}")

        manager_a = User(
            id=uuid4(),
            customer_id=tenant_a.id,
            email=f"manager-a-{uuid4()}@test.com",
            password_hash="hash",
            role="manager",
        )

        service_a = Service(id=uuid4(), customer_id=tenant_a.id, name="Стрижка (A)")
        service_b = Service(id=uuid4(), customer_id=tenant_b.id, name="Стрижка (B)")

        async with session_factory() as session:
            session.add_all([tenant_a, tenant_b, manager_a, service_a, service_b])
            await session.flush()

            price_a = PriceItem(
                id=uuid4(),
                customer_id=tenant_a.id,
                service_id=service_a.id,
                price=1000,
                currency="RUB",
            )
            price_b = PriceItem(
                id=uuid4(),
                customer_id=tenant_b.id,
                service_id=service_b.id,
                price=2000,
                currency="RUB",
            )
            session.add_all([price_a, price_b])
            await session.commit()

        return {
            "manager_a": manager_a,
            "price_a_id": price_a.id,
            "price_b_id": price_b.id,
        }

    async def test_manager_can_read_and_write_own_tenant_price(
        self, session_factory, client_with_real_db
    ):
        """Контрольная проверка: свои данные Manager видит и меняет нормально."""
        ctx = await self._seed_two_tenants(session_factory)
        headers = _headers_for(ctx["manager_a"])

        get_response = client_with_real_db.get(
            f"/api/v1/prices/{ctx['price_a_id']}", headers=headers
        )
        assert get_response.status_code == status.HTTP_200_OK
        assert float(get_response.json()["price"]) == 1000

        patch_response = client_with_real_db.patch(
            f"/api/v1/prices/{ctx['price_a_id']}",
            headers=headers,
            json={"price": 1500},
        )
        assert patch_response.status_code == status.HTTP_200_OK
        assert float(patch_response.json()["price"]) == 1500

    async def test_manager_cannot_read_other_tenant_price(
        self, session_factory, client_with_real_db
    ):
        ctx = await self._seed_two_tenants(session_factory)
        headers = _headers_for(ctx["manager_a"])

        response = client_with_real_db.get(
            f"/api/v1/prices/{ctx['price_b_id']}", headers=headers
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_manager_cannot_update_other_tenant_price(
        self, session_factory, client_with_real_db
    ):
        ctx = await self._seed_two_tenants(session_factory)
        headers = _headers_for(ctx["manager_a"])

        response = client_with_real_db.patch(
            f"/api/v1/prices/{ctx['price_b_id']}",
            headers=headers,
            json={"price": 999999},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Главное доказательство: цена tenant B в БД реально не изменилась —
        # проверяем не только код ответа, а факт в базе.
        async with session_factory() as session:
            result = await session.execute(
                select(PriceItem).where(PriceItem.id == ctx["price_b_id"])
            )
            price_b_after = result.scalars().first()
        assert float(price_b_after.price) == 2000

    async def test_manager_cannot_delete_other_tenant_price(
        self, session_factory, client_with_real_db
    ):
        ctx = await self._seed_two_tenants(session_factory)
        headers = _headers_for(ctx["manager_a"])

        response = client_with_real_db.delete(
            f"/api/v1/prices/{ctx['price_b_id']}", headers=headers
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Строка tenant B физически осталась в БД, а не была удалена.
        async with session_factory() as session:
            result = await session.execute(
                select(PriceItem).where(PriceItem.id == ctx["price_b_id"])
            )
            price_b_after = result.scalars().first()
        assert price_b_after is not None
