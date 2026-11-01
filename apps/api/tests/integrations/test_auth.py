from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from fastapi import status, Depends, FastAPI
from unittest.mock import MagicMock, patch

from app.core.security import hash_password, create_access_token
from app.models.phase2 import User
from app.api.dependencies import require_admin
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

TEST_ADMIN_CUSTOMER_ID = uuid4()
TEST_ADMIN_ID = uuid4()

MOCK_ADMIN = User(
    id=TEST_ADMIN_ID,
    customer_id=TEST_ADMIN_CUSTOMER_ID,
    email="admin@test.com",
    password_hash=TEST_HASH,
    role="admin",
)


@pytest.fixture
def manager_token_headers() -> dict:
    """Формирует заголовок авторизации JWT для менеджера."""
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
    """Формирует заголовок авторизации JWT для администратора."""
    token = create_access_token(
        data={
            "sub": str(TEST_ADMIN_ID),
            "customer_id": str(TEST_ADMIN_CUSTOMER_ID),
            "role": "admin",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_app() -> FastAPI:
    """Создает изолированное приложение FastAPI для тестов авторизации."""
    local_app = FastAPI()
    local_app.include_router(real_app.router)

    @local_app.get("/api/v1/test-admin-only-route")
    async def admin_only_route(_=Depends(require_admin)):
        return {"status": "ok"}

    return local_app


@pytest.fixture
def client(test_app: FastAPI) -> TestClient:
    """Создает клиент для изолированного тестового приложения."""
    return TestClient(test_app)


class TestAuthFlow:

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_login_success(self, mock_execute, client: TestClient):
        """Пользователь может залогиниться по email/password -> Возвращается JWT."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.post(
            "/api/v1/auth/login",
            data={"username": TEST_EMAIL, "password": TEST_PASSWORD},
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_login_wrong_password(self, mock_execute, client: TestClient):
        """Система возвращает 401 при неверном пароле."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.post(
            "/api/v1/auth/login",
            data={"username": TEST_EMAIL, "password": "wrong_password_here"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_get_me_success(
        self, mock_execute, client: TestClient, manager_token_headers: dict
    ):
        """/auth/me возвращает текущего пользователя без password_hash."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.get("/api/v1/auth/me", headers=manager_token_headers)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["email"] == TEST_EMAIL
        assert data["role"] == "manager"
        assert "password_hash" not in data

    def test_get_me_missing_token(self, client: TestClient):
        """Запрос без токена отклоняется (401)."""
        response = client.get("/api/v1/auth/me")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_manager_cannot_execute_admin_endpoints(
        self, mock_execute, client: TestClient, manager_token_headers: dict
    ):
        """Роль manager не может выполнять admin-only операции (403)."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.get(
            "/api/v1/test-admin-only-route", headers=manager_token_headers
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_admin_can_execute_admin_endpoints(
        self, mock_execute, client: TestClient, admin_token_headers: dict
    ):
        """Роль admin успешно выполняет admin-only операции (200)."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_ADMIN
        mock_execute.return_value = mock_result

        response = client.get(
            "/api/v1/test-admin-only-route", headers=admin_token_headers
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"status": "ok"}

    def test_user_email_must_be_globally_unique(self):
        """Email — логин: в модели User есть глобальный уникальный индекс по
        lower(email) (регистронезависимый, не привязан к customer_id)."""
        from sqlalchemy import Table

        table = User.__table__
        assert isinstance(table, Table), "User.__table__ не является объектом Table"

        email_indexes = [
            idx
            for idx in table.indexes
            if idx.unique
            and [str(e).replace(" ", "") for e in idx.expressions] == ["lower(email)"]
        ]
        assert email_indexes, "Нет уникального индекса по lower(email)"
        assert email_indexes[0].name == "uq_user_email_lower"

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_customer_id_cannot_be_overridden_from_query_body_or_path(
        self, mock_execute, client: TestClient, manager_token_headers: dict
    ):
        """Проверяет, что эндпоинт берет customer_id только из JWT, игнорируя query/path/body."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        alien_id = str(uuid4())
        response = client.get(
            f"/api/v1/auth/me?customer_id={alien_id}&id={alien_id}",
            headers=manager_token_headers,
        )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        assert data["customer_id"] == str(TEST_MANAGER_CUSTOMER_ID)
