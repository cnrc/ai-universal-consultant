"""
Интеграционные тесты для проверки tenant isolation.

Требует запущенный PostgreSQL с pgvector и применёнными миграциями.
Запуск: pytest -m integration tests/integrations/repositories/
"""

import uuid

import pytest

from app.models.phase2 import CustomerAccount, User
from app.repositories.base import BaseRepository
from app.repositories.tenant import BaseTenantRepository

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


TENANT_A_NAME = "Tenant A (isolation test)"
TENANT_B_NAME = "Tenant B (isolation test)"

USER_EMAIL_A = "user_a@test.ru"
USER_PASSWORD_HASH = "$argon2id$v=19$m=65536,t=3,p=4$..."
USER_ROLE_ADMIN = "admin"


async def _create_tenant(session, name: str) -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    return account.id


async def _create_user(session, customer_id: uuid.UUID, email: str) -> uuid.UUID:
    repo = BaseTenantRepository(session, customer_id, User)
    user = await repo.create(
        {
            "email": email,
            "password_hash": USER_PASSWORD_HASH,
            "role": USER_ROLE_ADMIN,
        }
    )
    return user.id


class TestCrossTenantGet:
    async def test_cannot_get_other_tenant_user_by_id(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)

            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)
            repo_b = BaseTenantRepository(session, tenant_b_id, User)

            user_from_a = await repo_a.get(user_a_id)
            user_from_b = await repo_b.get(user_a_id)

            assert user_from_a is not None
            assert user_from_a.id == user_a_id
            assert user_from_b is None


class TestCrossTenantUpdate:
    async def test_cannot_update_other_tenant_user(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)

            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_b = BaseTenantRepository(session, tenant_b_id, User)

            updated = await repo_b.update(user_a_id, {"role": "manager"})

            assert updated is None

    async def test_can_update_own_tenant_user(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)

            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)

            updated = await repo_a.update(user_a_id, {"role": "manager"})

            assert updated is not None
            assert updated.role == "manager"


class TestCrossTenantDelete:
    async def test_cannot_delete_other_tenant_user(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)

            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_b = BaseTenantRepository(session, tenant_b_id, User)

            deleted = await repo_b.delete(user_a_id)

            assert deleted is False

    async def test_can_delete_own_tenant_user(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)

            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)

            deleted = await repo_a.delete(user_a_id)

            assert deleted is True


class TestTenantCreate:
    async def test_create_injects_customer_id(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)
            user = await repo_a.create(
                {
                    "email": "inject_test@test.ru",
                    "password_hash": USER_PASSWORD_HASH,
                    "role": USER_ROLE_ADMIN,
                }
            )

            assert user.customer_id == tenant_a_id

    async def test_create_ignores_explicit_customer_id(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            fake_id = uuid.uuid4()

            repo_a = BaseTenantRepository(session, tenant_a_id, User)
            user = await repo_a.create(
                {
                    "customer_id": fake_id,
                    "email": "ignore_test@test.ru",
                    "password_hash": USER_PASSWORD_HASH,
                    "role": USER_ROLE_ADMIN,
                }
            )

            assert user.customer_id == tenant_a_id
            assert user.customer_id != fake_id


class TestUpdateCustomerIdProtection:
    async def test_update_raises_error_when_customer_id_provided(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)

            with pytest.raises(ValueError, match="customer_id cannot be updated"):
                await repo_a.update(
                    user_a_id, {"customer_id": uuid.uuid4(), "role": "manager"}
                )

    async def test_update_does_not_change_customer_id_on_own_tenant(
        self, session_factory
    ):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_a = BaseTenantRepository(session, tenant_a_id, User)
            updated = await repo_a.update(user_a_id, {"role": "manager"})

            assert updated is not None
            assert updated.customer_id == tenant_a_id

    async def test_update_other_tenant_raises_error_even_with_customer_id(
        self, session_factory
    ):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)
            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_b = BaseTenantRepository(session, tenant_b_id, User)

            with pytest.raises(ValueError, match="customer_id cannot be updated"):
                await repo_b.update(user_a_id, {"customer_id": tenant_b_id})

    async def test_update_other_tenant_returns_none_without_customer_id(
        self, session_factory
    ):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)
            user_a_id = await _create_user(session, tenant_a_id, USER_EMAIL_A)

            repo_b = BaseTenantRepository(session, tenant_b_id, User)
            result = await repo_b.update(user_a_id, {"role": "editor"})

            assert result is None


class TestTenantList:
    async def test_list_only_returns_own_tenant_users(self, session_factory):
        async with session_factory() as session:
            tenant_a_id = await _create_tenant(session, TENANT_A_NAME)
            tenant_b_id = await _create_tenant(session, TENANT_B_NAME)

            await _create_user(session, tenant_a_id, "list_test_a@test.ru")
            await _create_user(session, tenant_b_id, "list_test_b@test.ru")

            repo_a = BaseTenantRepository(session, tenant_a_id, User)
            users_a = await repo_a.list()

            assert len(users_a) == 1
            assert users_a[0].email == "list_test_a@test.ru"
