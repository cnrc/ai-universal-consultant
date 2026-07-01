import pytest

from app.models.phase2 import CustomerAccount
from app.repositories.base import BaseRepository
from app.services.customer_account import CustomerAccountService
from app.schemas.customer_account import CustomerAccountCreate, CustomerAccountUpdate

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


class TestCustomerAccountCRUD:
    async def test_create_customer_account(self, session_factory):
        async with session_factory() as session:
            service = CustomerAccountService(session)
            account = await service.create(
                CustomerAccountCreate(name="Test Org", description="Test desc")
            )
            assert account.name == "Test Org"
            assert account.description == "Test desc"
            assert account.status == "active"

    async def test_get_customer_account(self, session_factory):
        async with session_factory() as session:
            repo = BaseRepository(session, CustomerAccount)
            created = await repo.create({"name": "Get Test"})
            await session.commit()

            service = CustomerAccountService(session)
            found = await service.get(created.id)
            assert found is not None
            assert found.name == "Get Test"

    async def test_get_customer_account_not_found(self, session_factory):
        import uuid

        async with session_factory() as session:
            service = CustomerAccountService(session)
            result = await service.get(uuid.uuid4())
            assert result is None

    async def test_list_customer_accounts(self, session_factory):
        async with session_factory() as session:
            repo = BaseRepository(session, CustomerAccount)
            await repo.create({"name": "Org A"})
            await repo.create({"name": "Org B"})
            await session.commit()

            service = CustomerAccountService(session)
            accounts = await service.list()
            assert len(accounts) >= 2

    async def test_update_customer_account(self, session_factory):
        async with session_factory() as session:
            repo = BaseRepository(session, CustomerAccount)
            created = await repo.create({"name": "Old Name"})
            await session.commit()

            service = CustomerAccountService(session)
            updated = await service.update(
                created.id, CustomerAccountUpdate(name="New Name")
            )
            assert updated is not None
            assert updated.name == "New Name"

    async def test_update_customer_account_not_found(self, session_factory):
        import uuid

        async with session_factory() as session:
            service = CustomerAccountService(session)
            result = await service.update(
                uuid.uuid4(), CustomerAccountUpdate(name="Ghost")
            )
            assert result is None

    async def test_delete_customer_account(self, session_factory):
        async with session_factory() as session:
            repo = BaseRepository(session, CustomerAccount)
            created = await repo.create({"name": "To Delete"})
            await session.commit()

            service = CustomerAccountService(session)
            deleted = await service.delete(created.id)
            assert deleted is True

            found = await service.get(created.id)
            assert found is None

    async def test_delete_customer_account_not_found(self, session_factory):
        import uuid

        async with session_factory() as session:
            service = CustomerAccountService(session)
            result = await service.delete(uuid.uuid4())
            assert result is False
