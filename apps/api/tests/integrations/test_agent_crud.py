import uuid

import pytest
from fastapi import HTTPException

from app.models.phase2 import CustomerAccount
from app.repositories.base import BaseRepository
from app.schemas.agent import AgentCreate, AgentUpdate
from app.schemas.prompt_template import PromptTemplateCreate
from app.schemas.llm_provider_config import LlmProviderConfigCreate
from app.services.agent import AgentService
from app.services.prompt_template import PromptTemplateService
from app.services.llm_provider_config import LlmProviderConfigService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "Agent Test Tenant") -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


async def _create_prompt(session, cid: uuid.UUID, name: str = "default") -> uuid.UUID:
    svc = PromptTemplateService(session, cid)
    pt = await svc.create(
        PromptTemplateCreate(name=name, template_text="You are {{name}}")
    )
    return pt.id


async def _create_provider(session, cid: uuid.UUID, name: str = "timeweb") -> uuid.UUID:
    svc = LlmProviderConfigService(session, cid)
    pc = await svc.create(
        LlmProviderConfigCreate(
            provider_type=name,
            model_name="deepseek/deepseek-v4-flash",
            api_key_plaintext="sk-test",
        )
    )
    return pc.id


class TestAgentCRUD:
    async def test_create_agent(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            svc = AgentService(session, cid)
            agent = await svc.create(
                AgentCreate(name="Support Bot", tone_of_voice="friendly")
            )
            assert agent.name == "Support Bot"
            assert agent.tone_of_voice == "friendly"
            assert agent.is_active is True
            assert agent.customer_id == cid

    async def test_create_agent_with_references(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            pt_id = await _create_prompt(session, cid)
            pc_id = await _create_provider(session, cid)

            svc = AgentService(session, cid)
            agent = await svc.create(
                AgentCreate(
                    name="Smart Bot",
                    prompt_template_id=pt_id,
                    provider_config_id=pc_id,
                )
            )
            assert agent.prompt_template_id == pt_id
            assert agent.provider_config_id == pc_id

    async def test_create_agent_with_wrong_tenant_prompt_raises_404(
        self, session_factory
    ):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Tenant A")
            cid_b = await _create_tenant(session, "Tenant B")
            pt_id_a = await _create_prompt(session, cid_a)

            svc_b = AgentService(session, cid_b)
            with pytest.raises(HTTPException) as exc:
                await svc_b.create(
                    AgentCreate(
                        name="Bad Bot",
                        prompt_template_id=pt_id_a,
                    )
                )
            assert exc.value.status_code == 404

    async def test_create_agent_with_wrong_tenant_provider_raises_404(
        self, session_factory
    ):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Tenant A")
            cid_b = await _create_tenant(session, "Tenant B")
            pc_id_a = await _create_provider(session, cid_a)

            svc_b = AgentService(session, cid_b)
            with pytest.raises(HTTPException) as exc:
                await svc_b.create(
                    AgentCreate(
                        name="Bad Bot",
                        provider_config_id=pc_id_a,
                    )
                )
            assert exc.value.status_code == 404

    async def test_get_agent(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            svc = AgentService(session, cid)
            created = await svc.create(AgentCreate(name="Getter"))
            found = await svc.get(created.id)
            assert found is not None
            assert found.name == "Getter"

    async def test_tenant_isolation_get(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Agent A")
            cid_b = await _create_tenant(session, "Agent B")

            svc_a = AgentService(session, cid_a)
            created = await svc_a.create(AgentCreate(name="Secret Agent"))

            svc_b = AgentService(session, cid_b)
            found = await svc_b.get(created.id)
            assert found is None

    async def test_list_agents(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            svc = AgentService(session, cid)
            await svc.create(AgentCreate(name="Bot A"))
            await svc.create(AgentCreate(name="Bot B"))

            agents = await svc.list()
            assert len(agents) == 2

    async def test_tenant_isolation_list(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Agent A")
            cid_b = await _create_tenant(session, "Agent B")

            svc_a = AgentService(session, cid_a)
            await svc_a.create(AgentCreate(name="Bot A"))

            svc_b = AgentService(session, cid_b)
            agents_b = await svc_b.list()
            assert len(agents_b) == 0

    async def test_update_agent(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            svc = AgentService(session, cid)
            created = await svc.create(AgentCreate(name="Old Name"))
            updated = await svc.update(created.id, AgentUpdate(name="New Name"))
            assert updated is not None
            assert updated.name == "New Name"

    async def test_update_agent_with_cross_tenant_reference_raises_404(
        self, session_factory
    ):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Tenant A")
            cid_b = await _create_tenant(session, "Tenant B")
            pt_id_a = await _create_prompt(session, cid_a)

            svc_a = AgentService(session, cid_a)
            agent = await svc_a.create(AgentCreate(name="Mine"))

            svc_b = AgentService(session, cid_b)
            with pytest.raises(HTTPException) as exc:
                await svc_b.update(
                    agent.id,
                    AgentUpdate(prompt_template_id=pt_id_a),
                )
            assert exc.value.status_code == 404

    async def test_delete_agent(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            svc = AgentService(session, cid)
            created = await svc.create(AgentCreate(name="To Delete"))
            deleted = await svc.delete(created.id)
            assert deleted is True
            assert await svc.get(created.id) is None

    async def test_delete_cross_tenant_returns_false(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "Agent A")
            cid_b = await _create_tenant(session, "Agent B")

            svc_a = AgentService(session, cid_a)
            created = await svc_a.create(AgentCreate(name="Mine"))

            svc_b = AgentService(session, cid_b)
            result = await svc_b.delete(created.id)
            assert result is False
