"""CRUD организации через реальный HTTP API (/api/v1/customers).

Дополняет tests/integrations/test_customer_account_crud.py (который бьёт
по CustomerAccountService напрямую, без роутера, аутентификации и
tenant-проверок) и tests/integrations/test_customer_account_delete_cascade.py
(каскадное удаление). Здесь — права доступа (admin/manager), подмена
customer_id в пути и обычный happy path для get/me, list, patch, delete.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token, hash_password
from app.models.phase2 import CustomerAccount, User

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"


def _headers(user: User, tenant_id=None) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id is not None:
        headers["X-Tenant-ID"] = str(tenant_id)
    return headers


async def _create_org(
    session_factory: async_sessionmaker, name: str
) -> CustomerAccount:
    async with session_factory() as session:
        org = CustomerAccount(id=uuid4(), name=f"{name} {uuid4()}")
        session.add(org)
        await session.commit()
        return org


async def _create_user(
    session_factory: async_sessionmaker,
    customer_id,
    *,
    role: str = "manager",
    email: str | None = None,
) -> User:
    async with session_factory() as session:
        user = User(
            id=uuid4(),
            customer_id=customer_id,
            email=email or f"user-{uuid4().hex[:8]}@acme.io",
            password_hash=hash_password(PASSWORD),
            role=role,
            status="active",
        )
        session.add(user)
        await session.commit()
        return user


@pytest.fixture
async def platform(session_factory):
    org = await _create_org(session_factory, "Platform")
    admin = await _create_user(session_factory, org.id, role="admin")
    return org, admin


@pytest.fixture
async def tenant_a(session_factory):
    return await _create_org(session_factory, "Tenant A")


@pytest.fixture
async def tenant_b(session_factory):
    return await _create_org(session_factory, "Tenant B")


class TestGetMyOrganization:
    async def test_returns_own_organization(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.get("/api/v1/customers/me", headers=_headers(manager))

        assert response.status_code == 200
        assert response.json()["id"] == str(tenant_a.id)

    async def test_requires_authentication(self, api_client: TestClient):
        assert api_client.get("/api/v1/customers/me").status_code == 401


class TestListOrganizations:
    async def test_admin_sees_all_organizations(
        self, api_client: TestClient, platform, tenant_a, tenant_b
    ):
        _, admin = platform

        response = api_client.get("/api/v1/customers/", headers=_headers(admin))

        assert response.status_code == 200
        ids = {o["id"] for o in response.json()}
        assert {str(tenant_a.id), str(tenant_b.id)} <= ids

    async def test_manager_cannot_list_organizations(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.get("/api/v1/customers/", headers=_headers(manager))

        assert response.status_code == 403


class TestGetOrganizationById:
    async def test_manager_gets_own_organization(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.get(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(manager)
        )

        assert response.status_code == 200
        assert response.json()["name"] == tenant_a.name

    async def test_manager_cannot_get_another_organization_by_spoofing_id(
        self, api_client: TestClient, session_factory, tenant_a, tenant_b
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.get(
            f"/api/v1/customers/{tenant_b.id}", headers=_headers(manager)
        )

        assert response.status_code == 403

    async def test_admin_without_tenant_switch_cannot_get_another_organization(
        self, api_client: TestClient, platform, tenant_a
    ):
        """Admin по умолчанию видит себя как эффективный tenant = своя
        организация; без X-Tenant-ID подмена id в пути тоже даёт 403."""
        _, admin = platform

        response = api_client.get(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(admin)
        )

        assert response.status_code == 403

    async def test_admin_with_tenant_switch_gets_the_organization(
        self, api_client: TestClient, platform, tenant_a
    ):
        _, admin = platform

        response = api_client.get(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(admin, tenant_a.id)
        )

        assert response.status_code == 200
        assert response.json()["id"] == str(tenant_a.id)


class TestUpdateOrganization:
    async def test_manager_updates_own_organization(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.patch(
            f"/api/v1/customers/{tenant_a.id}",
            headers=_headers(manager),
            json={"description": "Updated description", "status": "archived"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["description"] == "Updated description"
        assert body["status"] == "archived"
        # Поле, не переданное в запросе, не затронуто.
        assert body["name"] == tenant_a.name

    async def test_manager_cannot_update_another_organization(
        self, api_client: TestClient, session_factory, tenant_a, tenant_b
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.patch(
            f"/api/v1/customers/{tenant_b.id}",
            headers=_headers(manager),
            json={"name": "Hijacked"},
        )

        assert response.status_code == 403

    async def test_empty_body_is_a_no_op(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.patch(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(manager), json={}
        )

        assert response.status_code == 200
        assert response.json()["name"] == tenant_a.name

    async def test_switching_to_nonexistent_tenant_silently_falls_back_to_own_org(
        self, api_client: TestClient, platform
    ):
        """X-Tenant-ID с несуществующим id не даёт 404/500: get_effective_
        customer_id тихо откатывается на собственную организацию admin'а
        (see app.api.dependencies.get_effective_customer_id), так что путь
        в пути (ghost_id) расходится с effective_customer_id и даёт 403 —
        а не доступ к несуществующей организации."""
        platform_org, admin = platform
        ghost_id = uuid4()

        response = api_client.patch(
            f"/api/v1/customers/{ghost_id}",
            headers=_headers(admin, ghost_id),
            json={"name": "Ghost"},
        )

        assert response.status_code == 403

        # Сама организация admin'а при этом осталась доступна как обычно.
        own = api_client.patch(
            f"/api/v1/customers/{platform_org.id}",
            headers=_headers(admin, ghost_id),
            json={"description": "still works"},
        )
        assert own.status_code == 200


class TestDeleteOrganizationPermissions:
    """Happy-path удаления (в т.ч. каскадного) — в
    test_customer_account_delete_cascade.py. Здесь — права доступа."""

    async def test_manager_cannot_delete_organization(
        self, api_client: TestClient, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)

        response = api_client.delete(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(manager)
        )

        assert response.status_code == 403
        async with session_factory() as session:
            assert await session.get(CustomerAccount, tenant_a.id) is not None

    async def test_admin_without_tenant_switch_cannot_delete_another_organization(
        self, api_client: TestClient, session_factory, platform, tenant_a
    ):
        _, admin = platform

        response = api_client.delete(
            f"/api/v1/customers/{tenant_a.id}", headers=_headers(admin)
        )

        assert response.status_code == 403
        async with session_factory() as session:
            assert await session.get(CustomerAccount, tenant_a.id) is not None

    async def test_delete_with_nonexistent_tenant_header_is_forbidden_not_404(
        self, api_client: TestClient, platform
    ):
        """Тот же откат к своей организации, что и в update: несуществующий
        X-Tenant-ID не открывает (и не выдаёт 404 для) произвольный id."""
        _, admin = platform
        ghost_id = uuid4()

        response = api_client.delete(
            f"/api/v1/customers/{ghost_id}", headers=_headers(admin, ghost_id)
        )

        assert response.status_code == 403
