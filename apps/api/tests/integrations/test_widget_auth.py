import secrets
from uuid import uuid4
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from fastapi import status, Depends, FastAPI
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, create_access_token, hash_widget_api_key
from app.models.phase2 import User, ApiKey, ApiKeyDomain
from app.api.dependencies import get_widget_context, get_db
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

TEST_ADMIN_USER_ID = uuid4()
MOCK_ADMIN_USER = User(
    id=TEST_ADMIN_USER_ID,
    customer_id=TEST_MANAGER_CUSTOMER_ID,
    email="admin@test.com",
    password_hash=TEST_HASH,
    role="admin",
)

TEST_PUBLIC_ID = secrets.token_hex(8)
TEST_SECRET_PART = "securetokenforwebwidget32bytes"

TEST_RAW_API_KEY = f"wgt_live_{TEST_PUBLIC_ID}_{TEST_SECRET_PART}"

TEST_ARGON_HASH = hash_widget_api_key(TEST_SECRET_PART)

TEST_AGENT_ID = uuid4()
TEST_KEY_ID = uuid4()

MOCK_API_KEY = ApiKey(
    id=TEST_KEY_ID,
    customer_id=TEST_MANAGER_CUSTOMER_ID,
    agent_id=TEST_AGENT_ID,
    public_id=TEST_PUBLIC_ID,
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

TEST_REGULAR_USER_ID = uuid4()


@pytest.fixture
def user_token_headers() -> dict:
    """Формирует заголовок авторизации JWT для обычного пользователя (не менеджера/админа)."""
    token = create_access_token(
        data={
            "sub": str(TEST_REGULAR_USER_ID),
            "customer_id": str(TEST_MANAGER_CUSTOMER_ID),
            "role": "user",
        }
    )
    return {"Authorization": f"Bearer {token}"}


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
def admin_token_headers() -> dict:
    """Формирует заголовок авторизации JWT для администратора.

    integrations.manage (управление widget-ключами и доменами) по
    умолчанию есть только у admin — см. app.core.capabilities.
    """
    token = create_access_token(
        data={
            "sub": str(TEST_ADMIN_USER_ID),
            "customer_id": str(TEST_MANAGER_CUSTOMER_ID),
            "role": "admin",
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

    @patch("sqlalchemy.ext.asyncio.AsyncSession.refresh")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.commit")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_create_api_key_success(
        self,
        mock_execute,
        mock_commit,
        mock_refresh,
        client: TestClient,
        admin_token_headers: dict,
    ):
        """Admin (обладатель integrations.manage) может успешно выпустить API-ключ для агента."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_ADMIN_USER

        from app.models.phase2 import Agent

        mock_agent = Agent(
            id=TEST_AGENT_ID, customer_id=TEST_MANAGER_CUSTOMER_ID, name="ИИ Агент"
        )
        mock_agent_res = MagicMock()
        mock_agent_res.scalar_one_or_none.return_value = mock_agent

        mock_execute.side_effect = [mock_user_res, mock_agent_res]

        async def fake_refresh(instance, *args, **kwargs):
            if not hasattr(instance, "id") or instance.id is None:
                instance.id = uuid4()
            instance.created_at = datetime.now()
            return None

        mock_refresh.side_effect = fake_refresh

        response = client.post(
            "/api/v1/widget-access/keys",
            json={"agent_id": str(TEST_AGENT_ID), "name": "Основной сайт"},
            headers=admin_token_headers,
        )
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert "api_key" in data
        assert data["api_key"].startswith("wgt_live_")
        assert data["customer_id"] == str(TEST_MANAGER_CUSTOMER_ID)
        assert data["agent_id"] == str(TEST_AGENT_ID)
        assert "public_id" in data

    @patch("sqlalchemy.ext.asyncio.AsyncSession.refresh")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.commit")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_rotate_api_key_success(
        self,
        mock_execute,
        mock_commit,
        mock_refresh,
        client: TestClient,
        admin_token_headers: dict,
    ):
        """Admin (обладатель integrations.manage) может успешно выполнить ротацию существующего ключа."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_ADMIN_USER

        mock_api_key_copy = ApiKey(
            id=TEST_KEY_ID,
            customer_id=TEST_MANAGER_CUSTOMER_ID,
            agent_id=TEST_AGENT_ID,
            public_id=TEST_PUBLIC_ID,
            key_hash=TEST_ARGON_HASH,
            name="Основной сайт",
        )
        mock_key_res = MagicMock()
        mock_key_res.scalar_one_or_none.return_value = mock_api_key_copy

        mock_execute.side_effect = [mock_user_res, mock_key_res]

        async def fake_refresh(instance, *args, **kwargs):
            return None

        mock_refresh.side_effect = fake_refresh

        response = client.post(
            f"/api/v1/widget-access/keys/{TEST_KEY_ID}/rotate",
            headers=admin_token_headers,
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "api_key" in data
        assert data["api_key"].startswith("wgt_live_")
        assert data["api_key"] != TEST_RAW_API_KEY
        assert "public_id" in data
        assert data["public_id"] != TEST_PUBLIC_ID

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_create_api_key_by_manager_without_capability_returns_403(
        self,
        mock_execute,
        client: TestClient,
        manager_token_headers: dict,
    ):
        """Manager по умолчанию не имеет integrations.manage — 403, а не 201.

        Раньше создание widget API-ключей проверялось грубо
        (require_manager_or_admin), поэтому менеджер мог их создавать.
        После перехода на явные capabilities это больше не так по
        умолчанию — см. app.core.capabilities.ROLE_CAPABILITIES.
        """
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_user_res

        response = client.post(
            "/api/v1/widget-access/keys",
            json={"agent_id": str(TEST_AGENT_ID), "name": "Основной сайт"},
            headers=manager_token_headers,
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "integrations.manage" in response.json()["detail"]

    def test_widget_auth_valid_key_and_domain(self):
        """Виджет успешно авторизуется при валидном ключе и совпадении домена из белого списка."""
        local_app = FastAPI()
        local_app.include_router(real_app.router)

        @local_app.post("/api/v1/widget/messages")
        async def widget_message_route(auth=Depends(get_widget_context)):
            return {
                "status": "ok",
                "customer_id": str(auth.customer_id),
                "agent_id": str(auth.agent_id),
            }

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = MOCK_API_KEY
        mock_result.scalars.return_value.first.return_value = MOCK_DOMAIN

        mock_session = MagicMock(spec=AsyncSession)
        mock_session.execute = AsyncMock(return_value=mock_result)

        async def override_get_db():
            return mock_session

        local_app.dependency_overrides[get_db] = override_get_db

        client = TestClient(local_app)
        response = client.post(
            "/api/v1/widget/messages",
            headers={
                "X-Widget-API-Key": TEST_RAW_API_KEY,
                "Origin": f"https://{TEST_DOMAIN_NAME}",
            },
        )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["customer_id"] == str(TEST_MANAGER_CUSTOMER_ID)
        assert data["agent_id"] == str(TEST_AGENT_ID)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_widget_auth_invalid_api_key(self, mock_execute, client: TestClient):
        """Система возвращает 401 Unauthorized при невалидном API-ключе виджета."""
        mock_key_res = MagicMock()
        mock_key_res.scalar_one_or_none.return_value = None
        mock_execute.return_value = mock_key_res

        response = client.post(
            "/api/v1/widget/messages",
            headers={
                "X-Widget-API-Key": f"wgt_live_{TEST_PUBLIC_ID}_wrongsecretpart",
                "Origin": f"https://{TEST_DOMAIN_NAME}",
            },
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_widget_auth_stranger_domain(self):
        """Запрос с чужого домена отклоняется с кодом 403 Forbidden."""
        local_app = FastAPI()
        local_app.include_router(real_app.router)

        @local_app.post("/api/v1/widget/messages")
        async def widget_message_route(auth=Depends(get_widget_context)):
            return {
                "status": "ok",
                "customer_id": str(auth.customer_id),
                "agent_id": str(auth.agent_id),
            }

        mock_key_res = MagicMock()
        mock_key_res.scalar_one_or_none.return_value = MOCK_API_KEY
        mock_domain_res = MagicMock()
        mock_domain_res.scalars.return_value.first.return_value = None

        mock_session = MagicMock(spec=AsyncSession)
        mock_session.execute = AsyncMock(side_effect=[mock_key_res, mock_domain_res])

        async def override_get_db():
            return mock_session

        local_app.dependency_overrides[get_db] = override_get_db

        client = TestClient(local_app)
        response = client.post(
            "/api/v1/widget/messages",
            headers={
                "X-Widget-API-Key": TEST_RAW_API_KEY,
                "Origin": "https://evil-attacker.com",
            },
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
        assert isinstance(
            table, Table
        ), "ApiKeyDomain.__table__ не является объектом Table"

        constraints = [c for c in table.constraints if isinstance(c, UniqueConstraint)]

        constraint_exists = any(
            set(["customer_id", "api_key_id", "domain_name"]).issubset(
                set(c.columns.keys())
            )
            for c in constraints
        )
        assert (
            constraint_exists
        ), "На таблице доменов отсутствует UniqueConstraint для связки тенант-ключ-домен"

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_create_api_key_by_regular_user_returns_403(
        self,
        mock_execute,
        client: TestClient,
        user_token_headers: dict,
    ):
        """Обычный пользователь (не менеджер/админ) получает 403 Forbidden при попытке создать ключ."""
        mock_regular_user = User(
            id=TEST_REGULAR_USER_ID,
            customer_id=TEST_MANAGER_CUSTOMER_ID,
            email="user@test.com",
            password_hash=TEST_HASH,
            role="user",
        )
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = mock_regular_user
        mock_execute.return_value = mock_user_res

        response = client.post(
            "/api/v1/widget-access/keys",
            json={"agent_id": str(TEST_AGENT_ID), "name": "Попытка обычного юзера"},
            headers=user_token_headers,
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "integrations.manage" in response.json()["detail"]
