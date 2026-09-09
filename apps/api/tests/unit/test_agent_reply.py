from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.models.phase2 import Agent, LlmProviderConfig, PromptTemplate, KnowledgeChunk
from app.schemas.agent import AgentReplyResponse
from app.services.agent import AgentService

pytestmark = pytest.mark.unit


@pytest.fixture
def customer_id() -> UUID:
    return uuid4()


@pytest.fixture
def agent_id() -> UUID:
    return uuid4()


@pytest.fixture
def provider_config_id() -> UUID:
    return uuid4()


@pytest.fixture
def prompt_template_id() -> UUID:
    return uuid4()


@pytest.fixture
def mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.delete = AsyncMock()
    return session


@pytest.fixture
def mock_agent(
    agent_id, customer_id, provider_config_id, prompt_template_id
) -> MagicMock:
    agent = MagicMock(spec=Agent)
    agent.id = agent_id
    agent.customer_id = customer_id
    agent.name = "Test Agent"
    agent.is_active = True
    agent.tone_of_voice = "Дружелюбный"
    agent.provider_config_id = provider_config_id
    agent.prompt_template_id = prompt_template_id
    return agent


@pytest.fixture
def mock_provider_config(provider_config_id, customer_id) -> MagicMock:
    cfg = MagicMock(spec=LlmProviderConfig)
    cfg.id = provider_config_id
    cfg.customer_id = customer_id
    cfg.provider_type = "timeweb"
    cfg.model_name = "deepseek/deepseek-v4-flash"
    cfg.api_key_encrypted = b"v1:encrypted_key"
    cfg.settings = None
    return cfg


@pytest.fixture
def mock_prompt_template(prompt_template_id, customer_id) -> MagicMock:
    pt = MagicMock(spec=PromptTemplate)
    pt.id = prompt_template_id
    pt.customer_id = customer_id
    pt.name = "main"
    pt.template_text = "Ты — консультант по товарам и услугам."
    return pt


@pytest.fixture
def mock_chunks(customer_id) -> list[MagicMock]:
    chunks = []
    for i in range(2):
        c = MagicMock(spec=KnowledgeChunk)
        c.id = uuid4()
        c.customer_id = customer_id
        c.chunk_index = i
        c.content = f"Содержимое чанка {i + 1}"
        chunks.append(c)
    return chunks


@pytest.fixture
def service(mock_session, customer_id) -> AgentService:
    return AgentService(mock_session, customer_id)


class TestAgentReply:
    async def _setup_repo_mocks(
        self, service, mock_agent, mock_provider_config, mock_prompt_template
    ):
        patchers = [
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
        ]
        for p in patchers:
            p.start()
        self._repo_patchers = patchers

    async def _teardown_repo_mocks(self):
        for p in self._repo_patchers:
            p.stop()

    async def test_reply_success(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Здравствуйте! Чем могу помочь?", '
                '"intent": "greeting", '
                '"need_escalation": false, '
                '"confidence": 0.95, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Привет!",
                dialog_history=None,
            )

        assert isinstance(result, AgentReplyResponse)
        assert result.answer == "Здравствуйте! Чем могу помочь?"
        assert result.intent == "greeting"
        assert result.need_escalation is False
        assert result.confidence == 0.95
        assert result.suggested_order_items == []
        assert len(result.used_chunks) == 2

        mock_llm.generate.assert_called_once()

        call_msg = mock_llm.generate.call_args[0][0]
        roles = [m.role for m in call_msg]
        assert "system" in roles
        assert "user" in roles

    async def test_reply_with_low_confidence_sets_escalation(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Не уверен в ответе.", '
                '"intent": "other", '
                '"need_escalation": true, '
                '"confidence": 0.2, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Что-то сложное...",
            )

        assert result.confidence == 0.2
        assert result.need_escalation is True

    async def test_reply_user_asks_for_manager(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Соединяю с менеджером.", '
                '"intent": "escalation", '
                '"need_escalation": true, '
                '"confidence": 1.0, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Позовите менеджера!",
            )

        assert result.need_escalation is True
        assert result.intent == "escalation"

    async def test_reply_with_pricing_context(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        pricelist = {
            "products": [
                {
                    "sku": "TOOL-001",
                    "name": "Дрель",
                    "price": 4999.0,
                    "currency": "RUB",
                }
            ],
            "services": [],
        }

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value=pricelist,
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Дрель стоит 4999 руб.", '
                '"intent": "pricing", '
                '"need_escalation": false, '
                '"confidence": 0.9, '
                '"suggested_order_items": [{"sku_or_name": "TOOL-001", "quantity": 1}]}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Сколько стоит дрель?",
            )

        assert result.answer == "Дрель стоит 4999 руб."
        assert result.intent == "pricing"
        assert len(result.suggested_order_items) == 1
        assert result.suggested_order_items[0]["sku_or_name"] == "TOOL-001"

    async def test_reply_with_dialog_history(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        history = [
            {"role": "user", "content": "Какие есть товары?"},
            {"role": "assistant", "content": "У нас есть дрель и пила."},
        ]

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Да, можем помочь с выбором.", '
                '"intent": "product_inquiry", '
                '"need_escalation": false, '
                '"confidence": 0.9, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Расскажите подробнее",
                dialog_history=history,
            )

        assert result.answer == "Да, можем помочь с выбором."

        call_msg = mock_llm.generate.call_args[0][0]
        call_roles = [m.role for m in call_msg]
        assert call_roles.count("user") == 2
        assert call_roles.count("assistant") == 1

    async def test_reply_invalid_dialog_history_skipped(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        history = [
            {"role": "user", "content": "Привет"},
            {"role": "invalid_role", "content": "should be skipped"},
            {"role": "", "content": "also skipped"},
            {"role": "assistant", "content": "Здравствуйте!"},
        ]

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Привет!", '
                '"intent": "greeting", '
                '"need_escalation": false, '
                '"confidence": 0.9, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            await service.reply(
                agent_id=mock_agent.id,
                message="Как дела?",
                dialog_history=history,
            )

        call_msg = mock_llm.generate.call_args[0][0]
        call_roles = [m.role for m in call_msg]
        assert call_roles.count("user") == 2
        assert call_roles.count("assistant") == 1
        assert call_roles.count("invalid_role") == 0

    async def test_reply_json_edge_cases(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": 123, '
                '"intent": null, '
                '"need_escalation": "maybe", '
                '"confidence": 99.9, '
                '"suggested_order_items": "not_a_list"}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="test",
            )

        assert result.answer == "123"
        assert result.intent == "other"
        assert result.need_escalation is False
        assert result.confidence == 1.0
        assert result.suggested_order_items == []

    async def test_reply_agent_not_found(
        self,
        service: AgentService,
    ):
        with patch.object(service._repo, "get", return_value=None):
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc_info:
                await service.reply(
                    agent_id=uuid4(),
                    message="test",
                )
            assert exc_info.value.status_code == 404

    async def test_reply_agent_disabled(
        self,
        service: AgentService,
        mock_agent,
    ):
        disabled_agent = MagicMock(spec=Agent)
        disabled_agent.id = mock_agent.id
        disabled_agent.customer_id = mock_agent.customer_id
        disabled_agent.name = mock_agent.name
        disabled_agent.is_active = False
        disabled_agent.tone_of_voice = mock_agent.tone_of_voice
        disabled_agent.provider_config_id = mock_agent.provider_config_id
        disabled_agent.prompt_template_id = mock_agent.prompt_template_id

        with patch.object(service._repo, "get", return_value=disabled_agent):
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )
            assert exc_info.value.status_code == 403
            assert "disabled" in exc_info.value.detail.lower()

    async def test_reply_no_provider_configured(
        self,
        service: AgentService,
        mock_agent,
    ):
        mock_agent_without_provider = MagicMock(spec=Agent)
        mock_agent_without_provider.id = mock_agent.id
        mock_agent_without_provider.customer_id = mock_agent.customer_id
        mock_agent_without_provider.name = mock_agent.name
        mock_agent_without_provider.is_active = mock_agent.is_active
        mock_agent_without_provider.tone_of_voice = mock_agent.tone_of_voice
        mock_agent_without_provider.provider_config_id = None
        mock_agent_without_provider.prompt_template_id = mock_agent.prompt_template_id

        with patch.object(
            service._repo, "get", return_value=mock_agent_without_provider
        ):
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )
            assert exc_info.value.status_code == 400

    async def test_reply_non_json_response_fallback(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = "Просто текстовый ответ без JSON"
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="Привет!",
            )

        assert result.answer == "Просто текстовый ответ без JSON"
        assert result.intent == "other"
        assert result.need_escalation is False
        assert result.confidence == 0.5
        assert result.suggested_order_items == []

    async def test_reply_with_provider_settings_base_url(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        mock_provider_config_with_url = MagicMock(spec=LlmProviderConfig)
        mock_provider_config_with_url.id = mock_provider_config.id
        mock_provider_config_with_url.customer_id = mock_provider_config.customer_id
        mock_provider_config_with_url.provider_type = "timeweb"
        mock_provider_config_with_url.model_name = "deepseek/deepseek-v4-flash"
        mock_provider_config_with_url.api_key_encrypted = b"v1:encrypted_key"
        mock_provider_config_with_url.settings = {
            "base_url": "https://custom.api.example.com/v1"
        }

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo,
                "get",
                return_value=mock_provider_config_with_url,
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-custom"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                return_value={"products": [], "services": []},
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = (
                '{"answer": "Ответ через кастомный URL.", '
                '"intent": "other", '
                '"need_escalation": false, '
                '"confidence": 0.8, '
                '"suggested_order_items": []}'
            )
            mock_provider_factory.return_value = mock_llm

            result = await service.reply(
                agent_id=mock_agent.id,
                message="test",
            )

        assert result.answer == "Ответ через кастомный URL."
        mock_provider_factory.assert_called_once()
        config_arg = mock_provider_factory.call_args[0][1]
        assert config_arg.api_key == "sk-custom"
        assert config_arg.base_url == "https://custom.api.example.com/v1"

    async def test_reply_budget_exhausted_before_db_get_agent(
        self,
        service: AgentService,
        mock_agent,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        exhausted_budget = TimeBudget(1.0)

        with (
            patch.object(service._repo, "get") as mock_repo_get,
            patch.object(service._provider_repo, "get") as mock_provider_get,
            patch.object(service._prompt_repo, "get") as mock_prompt_get,
            patch("app.services.agent.TimeBudget", return_value=exhausted_budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "db_get_agent"
            mock_repo_get.assert_not_called()
            mock_provider_get.assert_not_called()
            mock_prompt_get.assert_not_called()

    async def test_reply_budget_exhausted_before_db_get_provider_config(
        self,
        service: AgentService,
        mock_agent,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)

        async def _slow_agent(*args, **kwargs):
            budget._start -= 20.0
            return mock_agent

        with (
            patch.object(
                service._repo, "get", side_effect=_slow_agent
            ) as mock_repo_get,
            patch.object(service._provider_repo, "get") as mock_provider_get,
            patch.object(service._prompt_repo, "get") as mock_prompt_get,
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "db_get_provider_config"
            mock_repo_get.assert_called_once()
            mock_provider_get.assert_not_called()
            mock_prompt_get.assert_not_called()

    async def test_reply_budget_exhausted_before_db_get_prompt_template(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)

        async def _slow_provider(*args, **kwargs):
            budget._start -= 20.0
            return mock_provider_config

        with (
            patch.object(
                service._repo, "get", return_value=mock_agent
            ) as mock_repo_get,
            patch.object(
                service._provider_repo, "get", side_effect=_slow_provider
            ) as mock_provider_get,
            patch.object(service._prompt_repo, "get") as mock_prompt_get,
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "db_get_prompt_template"
            mock_repo_get.assert_called_once()
            mock_provider_get.assert_called_once()
            mock_prompt_get.assert_not_called()

    async def test_reply_budget_exhausted_before_rag(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)

        async def _slow_prompt(*args, **kwargs):
            budget._start -= 20.0
            return mock_prompt_template

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(service._prompt_repo, "get", side_effect=_slow_prompt),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
            ) as mock_rag,
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "rag_search"
            mock_rag.assert_not_called()

    async def test_reply_budget_exhausted_before_pricing(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)

        async def _slow_rag(*args, **kwargs):
            budget._start -= 20.0
            return mock_chunks

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                side_effect=_slow_rag,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
            ) as mock_pricing,
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "pricing_lookup"
            mock_pricing.assert_not_called()

    async def test_reply_budget_exhausted_before_llm(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)

        async def _slow_pricing(*args, **kwargs):
            budget._start -= 20.0
            return {"products": [], "services": []}

        with (
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                return_value=mock_chunks,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                side_effect=_slow_pricing,
            ),
            patch("app.services.agent.create_llm_provider") as mock_provider_factory,
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = '{"answer":"ok","intent":"other","need_escalation":false,"confidence":0.9,"suggested_order_items":[]}'
            mock_provider_factory.return_value = mock_llm

            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "llm_generate"
            mock_llm.generate.assert_not_called()

    async def test_reply_db_get_agent_timeout_cancels_operation(
        self,
        service: AgentService,
        mock_agent,
    ):
        import asyncio
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        was_cancelled = False

        async def _hanging_get(*args, **kwargs):
            nonlocal was_cancelled
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                was_cancelled = True
                raise
            return mock_agent

        with (
            patch("app.core.config.settings.MIN_RETRY_BUDGET_SECONDS", 0.02),
            patch("app.services.agent.TimeBudget", return_value=TimeBudget(0.05)),
            patch.object(service._repo, "get", side_effect=_hanging_get),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "db_get_agent"
            assert was_cancelled is True

    async def test_reply_pricing_lookup_timeout_cancels_operation(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
        mock_chunks,
    ):
        import asyncio
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)
        was_cancelled = False

        async def _hanging_pricing(*args, **kwargs):
            nonlocal was_cancelled
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                was_cancelled = True
                raise
            return {"products": [], "services": []}

        async def _make_budget_tiny(*args, **kwargs):
            budget._start = budget._start - 9.96
            return mock_chunks

        with (
            patch("app.core.config.settings.MIN_RETRY_BUDGET_SECONDS", 0.02),
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.agent.RagService.similarity_search",
                side_effect=_make_budget_tiny,
            ),
            patch(
                "app.services.agent.PriceLookupService.get_full_pricelist",
                side_effect=_hanging_pricing,
            ),
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "pricing_lookup"
            assert was_cancelled is True

    async def test_reply_vector_search_db_timeout_cancels_operation(
        self,
        service: AgentService,
        mock_agent,
        mock_provider_config,
        mock_prompt_template,
    ):
        import asyncio
        from app.core.provider_errors import ProviderBudgetExhaustedError
        from app.core.request_context import TimeBudget

        budget = TimeBudget(10.0)
        was_cancelled = False

        async def _hanging_vector_search(*args, **kwargs):
            nonlocal was_cancelled
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                was_cancelled = True
                raise
            return []

        async def _make_budget_tiny(*args, **kwargs):
            budget._start = budget._start - 9.96
            return [0.1] * 1536

        with (
            patch("app.core.config.settings.MIN_RETRY_BUDGET_SECONDS", 0.02),
            patch.object(service._repo, "get", return_value=mock_agent),
            patch.object(
                service._provider_repo, "get", return_value=mock_provider_config
            ),
            patch.object(
                service._prompt_repo, "get", return_value=mock_prompt_template
            ),
            patch("app.services.agent.decrypt_value", return_value="sk-test-key"),
            patch(
                "app.services.knowledge.rag.embed_text", side_effect=_make_budget_tiny
            ),
            patch(
                "app.repositories.rag.RagRepository.similarity_search",
                side_effect=_hanging_vector_search,
            ),
            patch("app.services.agent.TimeBudget", return_value=budget),
        ):
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await service.reply(
                    agent_id=mock_agent.id,
                    message="test",
                )

            assert exc_info.value.provider == "vector_search_db"
            assert was_cancelled is True
