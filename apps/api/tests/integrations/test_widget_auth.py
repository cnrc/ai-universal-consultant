from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from fastapi import status, Depends, FastAPI
from unittest.mock import MagicMock, patch

from app.core.security import hash_password, create_access_token, hash_widget_api_key
from app.models.phase2 import User, ApiKey, ApiKeyDomain
from app.api.dependencies import get_widget_context
from app.main import app as real_app

TEST_MANAGER_CUSTOMER_ID = uuid4()
TEST_USER_ID = uuid4()
TEST_EMAIL = "manager@test.com"
TEST_PASSWORD = "manager_password"
TEST_HASH = hash_password(TEST_PASSWORD)

MOCK_USER = User(
    id=TEST_USER_ID,
    customer_id=TEST_MANAGER_CUSTOMER_ID,
    email=TEST_EMAIL,
    password_hash=TEST_HASH,
    role="manager",
)

TEST_RAW_API_KEY = "wgt_live_secure_token_for_web_widget_32_bytes"
TEST_ARGON_HASH = hash_widget_api_key(TEST_RAW_API_KEY)
TEST_AGENT_ID = uuid4()
TEST_KEY_ID = uuid4()

MOCK_API_KEY = ApiKey(
    id=TEST_KEY_ID,
    customer_id=TEST_MANAGER_CUSTOMER_ID,
    agent_id=TEST_AGENT_ID,
    key_hash=TEST_ARGON_HASH,
    name="Основной сайт",
)

TEST_DOMAIN_NAME = "my-shop.ru"
MOCK_DOMAIN = ApiKeyDomain(
    id=uuid4(),
    customer_id=TEST_MANAGER_CUSTOMER_ID,
    api_key_id=TEST_KEY_ID,
    domain_name=TEST_DOMAIN_NAME,
)


@pytest.fixture
def manager_token_headers() -> dict:
    """Формирует заголовок авторизации JWT для менеджера админки."""
    token = create_access_token(
        data={
            "sub": str(TEST_USER_ID),
            "customer_id": str(TEST_MANAGER_CUSTOMER_ID),
            "role": "manager",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_app() -> FastAPI:
    """Создает тестовое приложение и объявляет будущий публичный эндпоинт виджета."""
    local_app = FastAPI()
    local_app.include_router(real_app.router)


    @local_app.post("/api/v1/widget/messages")
    async def widget_message_route(auth=Depends(get_widget_context)):
        return {
            "status": "ok",
            "customer_id": str(auth.customer_id),
            "agent_id": str(auth.agent_id),
        }

    return local_app


@pytest.fixture
def client(test_app: FastAPI) -> TestClient:
    """Создает клиент для изолированного тестового приложения."""
    return TestClient(test_app)


class TestWidgetAuthFlow:

    @patch("sqlalchemy.ext.asyncio.AsyncSession.commit")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_create_api_key_success(self, mock_execute, mock_commit, client: TestClient, manager_token_headers: dict):
        """Менеджер организации может успешно выпустить API-ключ для агента."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER
        
        mock_execute.return_value = mock_user_res

        response = client.post(
            "/api/v1/widget-access/keys",
            json={"agent_id": str(TEST_AGENT_ID), "name": "Основной сайт"},
            headers=manager_token_headers,
        )
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert "api_key" in data
        assert data["api_key"].startswith("wgt_live_")
        assert data["customer_id"] == str(TEST_MANAGER_CUSTOMER_ID)
        assert data["agent_id"] == str(TEST_AGENT_ID)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.commit")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_rotate_api_key_success(self, mock_execute, mock_commit, client: TestClient, manager_token_headers: dict):
        """Менеджер организации может успешно выполнить ротацию существующего ключа."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER
        
        mock_key_res = MagicMock()
        mock_key_res.scalar_one_or_none.return_value = MOCK_API_KEY
        
        mock_execute.side_effect = [mock_user_res, mock_key_res]

        response = client.post(
            f"/api/v1/widget-access/keys/{TEST_KEY_ID}/rotate",
            headers=manager_token_headers,
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "api_key" in data
        assert data["api_key"] != TEST_RAW_API_KEY

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_widget_auth_valid_key_and_domain(self, mock_execute, client: TestClient):
        """Виджет успешно авторизуется при валидном ключе и совпадении домена из белого списка."""
        mock_keys_res = MagicMock()
        mock_keys_res.scalars.return_value.all.return_value = [MOCK_API_KEY]
        
        mock_domain_res = MagicMock()
        mock_domain_res.scalars.return_value.first.return_value = MOCK_DOMAIN
        
        mock_execute.side_effect = [mock_keys_res, mock_domain_res]

        response = client.post(
            "/api/v1/widget/messages",
            headers={"X-Widget-API-Key": TEST_RAW_API_KEY, "Origin": f"https://{TEST_DOMAIN_NAME}"},
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["customer_id"] == str(TEST_MANAGER_CUSTOMER_ID)
        assert data["agent_id"] == str(TEST_AGENT_ID)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_widget_auth_invalid_api_key(self, mock_execute, client: TestClient):
        """Система возвращает 401 Unauthorized при невалидном API-ключе виджета."""
        mock_keys_res = MagicMock()
        mock_keys_res.scalars.return_value.all.return_value = [MOCK_API_KEY]
        mock_execute.return_value = mock_keys_res

        response = client.post(
            "/api/v1/widget/messages",
            headers={"X-Widget-API-Key": "wgt_live_wrong_secret_key_value", "Origin": f"https://{TEST_DOMAIN_NAME}"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_widget_auth_stranger_domain(self, mock_execute, client: TestClient):
        """Запрос с чужого домена отклоняется с кодом 403 Forbidden."""
        mock_keys_res = MagicMock()
        mock_keys_res.scalars.return_value.all.return_value = [MOCK_API_KEY]
        
        mock_domain_res = MagicMock()
        mock_domain_res.scalars.return_value.first.return_value = None
        
        mock_execute.side_effect = [mock_keys_res, mock_domain_res]

        response = client.post(
            "/api/v1/widget/messages",
            headers={"X-Widget-API-Key": TEST_RAW_API_KEY, "Origin": "https://evil-attacker.com"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_widget_auth_missing_origin_header(self, mock_execute, client: TestClient):
        """Запрос без заголовков Origin и Referer отклоняется с кодом 403 Forbidden."""
        response = client.post(
            "/api/v1/widget/messages",
            headers={"X-Widget-API-Key": TEST_RAW_API_KEY},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_api_key_domain_uniqueness_constraints(self):
        """Проверяет наличие составного UniqueConstraint в структуре модели ApiKeyDomain БД."""
        from sqlalchemy import Table, UniqueConstraint

        table = ApiKeyDomain.__table__
        assert isinstance(table, Table), "ApiKeyDomain.__table__ не является объектом Table"

        constraints = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
        
        constraint_exists = any(
            set(["customer_id", "api_key_id", "domain_name"]).issubset(set(c.columns.keys()))
            for c in constraints
        )
        assert constraint_exists, "На таблице доменов отсутствует UniqueConstraint для связки тенант-ключ-домен"
