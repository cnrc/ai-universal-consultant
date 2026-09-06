from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.models.phase2 import User, CustomerAccount, Agent
from app.main import app

pytestmark = pytest.mark.unit

TEST_USER_ID = uuid4()
TEST_CUSTOMER_ID = uuid4()

MOCK_USER = User(
    id=TEST_USER_ID,
    customer_id=TEST_CUSTOMER_ID,
    email="admin@test.com",
    password_hash="hash",
    role="admin",
)

MOCK_MANAGER = User(
    id=uuid4(),
    customer_id=uuid4(),
    email="manager@test.com",
    password_hash="hash",
    role="manager",
)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers():
    token = create_access_token(
        data={
            "sub": str(TEST_USER_ID),
            "customer_id": str(TEST_CUSTOMER_ID),
            "role": "admin",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def manager_headers():
    token = create_access_token(
        data={
            "sub": str(MOCK_MANAGER.id),
            "customer_id": str(MOCK_MANAGER.customer_id),
            "role": "manager",
        }
    )
    return {"Authorization": f"Bearer {token}"}


def _make_mock_customer() -> CustomerAccount:
    account = MagicMock(spec=CustomerAccount)
    account.id = TEST_CUSTOMER_ID
    account.name = "Test Org"
    account.description = None
    account.status = "active"
    account.created_at = datetime.now(timezone.utc)
    return account


def _make_mock_agent() -> Agent:
    agent = MagicMock(spec=Agent)
    agent.id = uuid4()
    agent.customer_id = MOCK_MANAGER.customer_id
    agent.name = "Mock Bot"
    agent.is_active = True
    agent.tone_of_voice = None
    agent.provider_config_id = None
    agent.prompt_template_id = None
    agent.created_at = datetime.now(timezone.utc)
    agent.updated_at = datetime.now(timezone.utc)
    return agent


@patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
class TestCRUDAuthNoData:
    def test_customers_list_requires_auth(self, mock_execute, client):
        response = client.get("/api/v1/customers/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_customers_create_requires_admin(
        self, mock_execute, client, manager_headers
    ):
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_MANAGER
        mock_execute.return_value = mock_result

        response = client.post(
            "/api/v1/customers/",
            headers=manager_headers,
            json={"name": "Bad Org"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_agents_list_requires_auth(self, mock_execute, client):
        response = client.get("/api/v1/agents/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_agents_create_requires_auth(self, mock_execute, client):
        response = client.post(
            "/api/v1/agents/",
            json={"name": "Bot"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_prompt_templates_list_requires_auth(self, mock_execute, client):
        response = client.get("/api/v1/prompt-templates/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_llm_provider_configs_list_requires_auth(self, mock_execute, client):
        response = client.get("/api/v1/llm-provider-configs/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_prompt_templates_create_requires_auth(self, mock_execute, client):
        response = client.post(
            "/api/v1/prompt-templates/",
            json={"name": "T", "template_text": "t"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_llm_provider_configs_create_requires_auth(self, mock_execute, client):
        response = client.post(
            "/api/v1/llm-provider-configs/",
            json={
                "provider_type": "openai",
                "model_name": "gpt-4",
                "api_key_plaintext": "sk-test",
            },
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestCRUDAuthWithData:
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.services.customer_account.CustomerAccountService.get")
    def test_customers_me_works_for_auth_user(
        self, mock_svc_get, mock_execute, client, admin_headers
    ):
        mock_svc_get.return_value = _make_mock_customer()

        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.get("/api/v1/customers/me", headers=admin_headers)
        assert response.status_code == status.HTTP_200_OK

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.services.customer_account.CustomerAccountService.get")
    def test_customers_me_returns_customer_id_from_token(
        self, mock_svc_get, mock_execute, client, admin_headers
    ):
        mock_svc_get.return_value = _make_mock_customer()

        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        alien_id = str(uuid4())
        response = client.get(
            f"/api/v1/customers/me?customer_id={alien_id}",
            headers=admin_headers,
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["id"] == str(TEST_CUSTOMER_ID)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.services.agent.AgentService.create")
    def test_agents_create_forbidden_for_manager_without_capability(
        self, mock_svc_create, mock_execute, client, manager_headers
    ):
        """Manager по умолчанию не имеет agents.manage (см. app.core.capabilities).

        Права на Agents должны выдаваться явно, а не следовать из грубой
        проверки роли — поэтому создание агента менеджером без
        соответствующей capability запрещено.
        """
        mock_svc_create.return_value = _make_mock_agent()

        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_MANAGER
        mock_execute.return_value = mock_result

        response = client.post(
            "/api/v1/agents/",
            headers=manager_headers,
            json={"name": "Manager Bot"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
