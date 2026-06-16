import pytest
from uuid import uuid4
from httpx import AsyncClient
from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession  

from app.core.security import hash_password, create_access_token
from app.models.phase2 import User, CustomerAccount


@pytest.fixture
async def db_tenant(db_session: AsyncSession) -> CustomerAccount:
    """Создает тестовую организацию в базе данных."""
    tenant = CustomerAccount(
        id=uuid4(),
        name=f"Test Corp {uuid4().hex[:4]}",
        description="Тестовый тенант"
    )
    db_session.add(tenant)
    await db_session.commit()
    await db_session.refresh(tenant)
    return tenant


@pytest.fixture
async def db_manager_user(db_session: AsyncSession, db_tenant: CustomerAccount) -> dict:
    """Создает пользователя с ролью manager."""
    user_id = uuid4()
    raw_password = "manager_password"
    
    manager = User(
        id=user_id,
        customer_id=db_tenant.id,
        email="manager@test.com",
        password_hash=hash_password(raw_password),  
        role="manager"
    )
    db_session.add(manager)
    await db_session.commit()
    
    return {
        "id": user_id,
        "email": "manager@test.com",
        "password": raw_password,
        "customer_id": db_tenant.id,
        "role": "manager"
    }


@pytest.fixture
def manager_token_headers(db_manager_user: dict) -> dict:
    """Формирует заголовок авторизации JWT для менеджера."""
    token = create_access_token(
        data={
            "sub": str(db_manager_user["id"]),
            "customer_id": str(db_manager_user["customer_id"]),
            "role": db_manager_user["role"]
        }
    )
    return {"Authorization": f"Bearer {token}"}



@pytest.mark.asyncio
class TestAuthFlow:

    async def test_login_success(self, client: AsyncClient, db_manager_user: dict):
        """Пользователь может залогиниться по email/password -> Возвращается JWT."""
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": db_manager_user["email"],
                "password": db_manager_user["password"]
            }
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"


    async def test_login_wrong_password(self, client: AsyncClient, db_manager_user: dict):
        """Система возвращает 401 при неверном пароле."""
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": db_manager_user["email"],
                "password": "incorrect_password"
            }
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


    async def test_get_me_success(self, client: AsyncClient, db_manager_user: dict, manager_token_headers: dict):
        """/auth/me возвращает текущего пользователя без password_hash."""
        response = await client.get(
            "/api/v1/auth/me",
            headers=manager_token_headers
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["email"] == db_manager_user["email"]
        assert data["role"] == db_manager_user["role"]
        assert "password_hash" not in data


    async def test_get_me_missing_token(self, client: AsyncClient):
        """Запрос без токена отклоняется (401)."""
        response = await client.get("/api/v1/auth/me")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
