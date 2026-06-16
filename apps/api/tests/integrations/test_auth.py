from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from fastapi import status, Depends
from unittest.mock import MagicMock, patch

from app.core.security import hash_password, create_access_token
from app.models.phase2 import User
from app.api.dependencies import require_admin  
from app.main import app

@app.get("/api/v1/test-admin-only-route")
async def admin_only_route(_ = Depends(require_admin)):
    return {"status": "ok"}

TEST_USER_ID = uuid4()
TEST_CUSTOMER_ID = uuid4()
TEST_EMAIL = "manager@test.com"
TEST_PASSWORD = "manager_password"
TEST_HASH = hash_password(TEST_PASSWORD)

MOCK_USER = User(
    id=TEST_USER_ID,
    customer_id=TEST_CUSTOMER_ID,
    email=TEST_EMAIL,
    password_hash=TEST_HASH,
    role="manager"
)


@pytest.fixture
def manager_token_headers() -> dict:
    """Формирует заголовок авторизации JWT для менеджера."""
    token = create_access_token(
        data={
            "sub": str(TEST_USER_ID),
            "customer_id": str(TEST_CUSTOMER_ID),
            "role": "manager"
        }
    )
    return {"Authorization": f"Bearer {token}"}



class TestAuthFlow:

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_login_success(self, mock_execute, client: TestClient):
        """Пользователь может залогиниться по email/password -> Возвращается JWT."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.post(
            "/api/v1/auth/login",
            data={
                "username": TEST_EMAIL,
                "password": TEST_PASSWORD
            }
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
            data={
                "username": TEST_EMAIL,
                "password": "wrong_password_here"
            }
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_get_me_success(self, mock_execute, client: TestClient, manager_token_headers: dict):
        """/auth/me возвращает текущего пользователя без password_hash."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result

        response = client.get(
            "/api/v1/auth/me",
            headers=manager_token_headers
        )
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
    def test_manager_cannot_execute_admin_endpoints(self, mock_execute, client: TestClient, manager_token_headers: dict):
        """Роль manager не может выполнять admin-only операции (403)."""
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = MOCK_USER
        mock_execute.return_value = mock_result


        response = client.get(
            "/api/v1/test-admin-only-route", 
            headers=manager_token_headers
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
