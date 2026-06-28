import uuid

import pytest

from app.models.phase2 import CustomerAccount
from app.repositories.base import BaseRepository
from app.schemas.prompt_template import PromptTemplateCreate, PromptTemplateUpdate
from app.services.prompt_template import PromptTemplateService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "PT Test Tenant") -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


class TestPromptTemplateCRUD:
    async def test_create_prompt_template(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            pt = await service.create(
                PromptTemplateCreate(name="greeting", template_text="Hello {{name}}")
            )
            assert pt.name == "greeting"
            assert pt.template_text == "Hello {{name}}"
            assert pt.customer_id == cid

    async def test_get_prompt_template(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            created = await service.create(
                PromptTemplateCreate(name="get-test", template_text="text")
            )
            found = await service.get(created.id)
            assert found is not None
            assert found.name == "get-test"

    async def test_get_prompt_template_not_found(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            result = await service.get(uuid.uuid4())
            assert result is None

    async def test_tenant_isolation_get(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "PT Tenant A")
            cid_b = await _create_tenant(session, "PT Tenant B")

            service_a = PromptTemplateService(session, cid_a)
            created = await service_a.create(
                PromptTemplateCreate(name="secret", template_text="confidential")
            )

            service_b = PromptTemplateService(session, cid_b)
            found = await service_b.get(created.id)
            assert found is None

    async def test_list_prompt_templates(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            await service.create(PromptTemplateCreate(name="A", template_text="a"))
            await service.create(PromptTemplateCreate(name="B", template_text="b"))

            templates = await service.list()
            assert len(templates) == 2

    async def test_tenant_isolation_list(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "PT Tenant A")
            cid_b = await _create_tenant(session, "PT Tenant B")

            service_a = PromptTemplateService(session, cid_a)
            await service_a.create(PromptTemplateCreate(name="A", template_text="a"))

            service_b = PromptTemplateService(session, cid_b)
            templates_b = await service_b.list()
            assert len(templates_b) == 0

    async def test_update_prompt_template(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            created = await service.create(
                PromptTemplateCreate(name="old", template_text="old text")
            )
            updated = await service.update(created.id, PromptTemplateUpdate(name="new"))
            assert updated is not None
            assert updated.name == "new"
            assert updated.template_text == "old text"

    async def test_update_cross_tenant_returns_none(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "PT Tenant A")
            cid_b = await _create_tenant(session, "PT Tenant B")

            service_a = PromptTemplateService(session, cid_a)
            created = await service_a.create(
                PromptTemplateCreate(name="mine", template_text="x")
            )

            service_b = PromptTemplateService(session, cid_b)
            result = await service_b.update(
                created.id, PromptTemplateUpdate(name="yours")
            )
            assert result is None

    async def test_delete_prompt_template(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = PromptTemplateService(session, cid)
            created = await service.create(
                PromptTemplateCreate(name="del", template_text="delete me")
            )
            deleted = await service.delete(created.id)
            assert deleted is True
            assert await service.get(created.id) is None

    async def test_delete_cross_tenant_returns_false(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "PT Tenant A")
            cid_b = await _create_tenant(session, "PT Tenant B")

            service_a = PromptTemplateService(session, cid_a)
            created = await service_a.create(
                PromptTemplateCreate(name="mine", template_text="x")
            )

            service_b = PromptTemplateService(session, cid_b)
            result = await service_b.delete(created.id)
            assert result is False
