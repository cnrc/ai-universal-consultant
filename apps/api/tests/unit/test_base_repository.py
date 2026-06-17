"""
Unit-тесты для BaseRepository и BaseTenantRepository.

Используют моки вместо реальной БД.
"""

from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import String
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.repositories.base import BaseRepository
from app.repositories.tenant import BaseTenantRepository


class _Model(Base):
    __tablename__ = "_test"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)


class _TenantModel(Base):
    __tablename__ = "_test_tenant"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_id: Mapped[UUID] = mapped_column(nullable=False)


pytestmark = pytest.mark.unit


@pytest.fixture
def mock_session():
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.delete = AsyncMock()
    return session


class TestBaseRepository:
    async def test_get_returns_none_when_not_found(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo = BaseRepository(mock_session, _Model)
        result = await repo.get(uuid4())
        assert result is None

    async def test_get_returns_instance_when_found(self, mock_session):
        expected = _Model(id=uuid4(), name="test")
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=expected)
        )
        repo = BaseRepository(mock_session, _Model)
        result = await repo.get(uuid4())
        assert result is expected

    async def test_list_returns_all(self, mock_session):
        items = [_Model(id=uuid4(), name="a"), _Model(id=uuid4(), name="b")]
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = items
        mock_session.execute.return_value = mock_result

        repo = BaseRepository(mock_session, _Model)
        result = await repo.list()

        assert result == items

    async def test_list_with_filters(self, mock_session):
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_result

        repo = BaseRepository(mock_session, _Model)
        result = await repo.list(name="test")

        assert result == []
        executed_stmt = mock_session.execute.call_args[0][0]
        assert "name" in str(executed_stmt)

    async def test_create_adds_and_refreshes(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        repo = BaseRepository(mock_session, _Model)
        instance = await repo.create({"name": "new"})

        assert mock_session.add.called
        assert mock_session.refresh.called
        assert instance.name == "new"

    async def test_update_returns_none_when_not_found(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo = BaseRepository(mock_session, _Model)
        result = await repo.update(uuid4(), {"name": "updated"})
        assert result is None

    async def test_update_modifies_and_refreshes(self, mock_session):
        instance = _Model(id=uuid4(), name="old")
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=instance)
        )

        repo = BaseRepository(mock_session, _Model)
        result = await repo.update(instance.id, {"name": "updated"})

        assert result is not None
        assert result.name == "updated"
        assert mock_session.refresh.called

    async def test_delete_returns_false_when_not_found(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo = BaseRepository(mock_session, _Model)
        result = await repo.delete(uuid4())
        assert result is False

    async def test_delete_removes(self, mock_session):
        instance = _Model(id=uuid4(), name="delete-me")
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=instance)
        )

        repo = BaseRepository(mock_session, _Model)
        result = await repo.delete(instance.id)

        assert result is True
        assert mock_session.delete.called


class TestBaseTenantRepository:
    async def test_get_returns_none_when_not_found(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        result = await repo.get(uuid4())
        assert result is None

    async def test_get_filters_by_customer_id(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.get(uuid4())

        executed_stmt = mock_session.execute.call_args[0][0]
        compiled = str(executed_stmt)
        assert "customer_id" in compiled

    async def test_get_cross_tenant_returns_none(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo_b = BaseTenantRepository(mock_session, uuid4(), _TenantModel)
        result = await repo_b.get(uuid4())
        assert result is None

    async def test_list_filters_by_customer_id(self, mock_session):
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_result

        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.list()

        executed_stmt = mock_session.execute.call_args[0][0]
        assert "customer_id" in str(executed_stmt)

    async def test_create_injects_customer_id(self, mock_session):
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.create({"name": "test"})

        added_instance = mock_session.add.call_args[0][0]
        assert added_instance.customer_id == cid
        assert added_instance.name == "test"

    async def test_create_ignores_passed_customer_id(self, mock_session):
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.create({"customer_id": uuid4(), "name": "test"})

        added_instance = mock_session.add.call_args[0][0]
        assert added_instance.customer_id == cid

    async def test_update_filters_by_customer_id(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.update(uuid4(), {"name": "updated"})

        executed_stmt = mock_session.execute.call_args[0][0]
        assert "customer_id" in str(executed_stmt)

    async def test_update_returns_none_for_cross_tenant(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo_b = BaseTenantRepository(mock_session, uuid4(), _TenantModel)
        result = await repo_b.update(uuid4(), {"name": "x"})
        assert result is None

    async def test_update_raises_error_when_customer_id_provided(self, mock_session):
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        with pytest.raises(ValueError, match="customer_id cannot be updated"):
            await repo.update(uuid4(), {"customer_id": uuid4(), "name": "test"})

    async def test_delete_filters_by_customer_id(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        cid = uuid4()
        repo = BaseTenantRepository(mock_session, cid, _TenantModel)
        await repo.delete(uuid4())

        executed_stmt = mock_session.execute.call_args[0][0]
        assert "customer_id" in str(executed_stmt)

    async def test_delete_returns_false_for_cross_tenant(self, mock_session):
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )
        repo_b = BaseTenantRepository(mock_session, uuid4(), _TenantModel)
        result = await repo_b.delete(uuid4())
        assert result is False
