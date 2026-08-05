import uuid

import pytest

from app.models.phase2 import CustomerAccount
from app.repositories.base import BaseRepository
from app.schemas.llm_provider_config import (
    LlmProviderConfigCreate,
    LlmProviderConfigUpdate,
)
from app.services.llm_provider_config import LlmProviderConfigService
from app.core.crypto import decrypt_value

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
]


async def _create_tenant(session, name: str = "LLM Test Tenant") -> uuid.UUID:
    repo = BaseRepository(session, CustomerAccount)
    account = await repo.create({"name": name, "status": "active"})
    await session.commit()
    return account.id


class TestLlmProviderConfigCRUD:
    async def test_create_encrypts_api_key(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = LlmProviderConfigService(session, cid)
            config = await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="sk-test-key-12345",
                )
            )
            assert config.provider_type == "timeweb"
            assert config.model_name == "deepseek/deepseek-v4-flash"
            assert config.customer_id == cid
            raw = config.api_key_encrypted
            assert raw != b"sk-test-key-12345"
            decrypted = decrypt_value(raw)
            assert decrypted == "sk-test-key-12345"

    async def test_get_llm_provider_config(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = LlmProviderConfigService(session, cid)
            created = await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="key-1",
                )
            )
            found = await service.get(created.id)
            assert found is not None
            assert found.provider_type == "timeweb"

    async def test_tenant_isolation_get(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "LLM Tenant A")
            cid_b = await _create_tenant(session, "LLM Tenant B")

            service_a = LlmProviderConfigService(session, cid_a)
            created = await service_a.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="key-a",
                )
            )

            service_b = LlmProviderConfigService(session, cid_b)
            found = await service_b.get(created.id)
            assert found is None

    async def test_list_llm_provider_configs(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = LlmProviderConfigService(session, cid)
            await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="k1",
                )
            )
            await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-r1",
                    api_key_plaintext="k2",
                )
            )
            configs = await service.list()
            assert len(configs) == 2

    async def test_tenant_isolation_list(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "LLM Tenant A")
            cid_b = await _create_tenant(session, "LLM Tenant B")

            service_a = LlmProviderConfigService(session, cid_a)
            await service_a.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="ka",
                )
            )

            service_b = LlmProviderConfigService(session, cid_b)
            configs_b = await service_b.list()
            assert len(configs_b) == 0

    async def test_update_reencrypts_api_key(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = LlmProviderConfigService(session, cid)
            created = await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="old-key",
                )
            )
            updated = await service.update(
                created.id,
                LlmProviderConfigUpdate(api_key_plaintext="new-key"),
            )
            assert updated is not None
            decrypted = decrypt_value(updated.api_key_encrypted)
            assert decrypted == "new-key"

    async def test_delete_llm_provider_config(self, session_factory):
        async with session_factory() as session:
            cid = await _create_tenant(session)
            service = LlmProviderConfigService(session, cid)
            created = await service.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="del-key",
                )
            )
            deleted = await service.delete(created.id)
            assert deleted is True

    async def test_delete_cross_tenant_returns_false(self, session_factory):
        async with session_factory() as session:
            cid_a = await _create_tenant(session, "LLM Tenant A")
            cid_b = await _create_tenant(session, "LLM Tenant B")

            service_a = LlmProviderConfigService(session, cid_a)
            created = await service_a.create(
                LlmProviderConfigCreate(
                    provider_type="timeweb",
                    model_name="deepseek/deepseek-v4-flash",
                    api_key_plaintext="ka",
                )
            )

            service_b = LlmProviderConfigService(session, cid_b)
            result = await service_b.delete(created.id)
            assert result is False
