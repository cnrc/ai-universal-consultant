"""Тесты на модель capabilities (app.core.capabilities) и на то, что
customer_id для tenant isolation берётся только из авторизации, а не
может быть подменён.

Два уровня тестов:
1. Чистые unit-тесты матрицы role -> capabilities (без HTTP/DB).
2. HTTP-тесты с минимум двумя разными tenant и пользователями обеих
   ролей (admin/manager), мокающие БД так же, как tests/unit/test_crud_auth.py:
   - Manager видит и может использовать разрешённые по умолчанию
     возможности (chats.read) только в пределах СВОЕЙ организации.
   - Manager получает 403 на возможностях, которые ему не выданы
     (agents.read, prompts.read, integrations.manage).
   - Admin, обладающий всеми capabilities, эти же операции выполняет.
   - Заголовок X-Tenant-ID, тело запроса и query-параметры не могут
     заставить backend отдать данные чужого tenant: для не-admin
     customer_id всегда берётся из JWT и не переопределяется.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.core.capabilities import (
    ADMIN_ROLE,
    MANAGER_ROLE,
    Capability,
    get_capabilities_for_role,
)
from app.core.security import create_access_token
from app.models.phase2 import User
from app.main import app

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 1. Чистые unit-тесты матрицы role -> capabilities
# ---------------------------------------------------------------------------


class TestCapabilityMatrix:
    def test_admin_has_all_fixed_capabilities(self):
        admin_caps = get_capabilities_for_role(ADMIN_ROLE)
        assert admin_caps == frozenset(Capability)

    def test_manager_has_expected_baseline_capabilities(self):
        manager_caps = get_capabilities_for_role(MANAGER_ROLE)
        assert manager_caps == {
            Capability.CHATS_READ,
            Capability.CHATS_REPLY,
            Capability.KNOWLEDGE_READ,
            Capability.KNOWLEDGE_WRITE,
            Capability.PRICING_READ,
            Capability.PRICING_WRITE,
            Capability.ANALYTICS_READ,
        }

    def test_manager_does_not_get_explicit_domains_by_default(self):
        """Agents/Prompts/Integrations/Users выдаются manager только явно."""
        manager_caps = get_capabilities_for_role(MANAGER_ROLE)
        explicit_domain_caps = {
            Capability.AGENTS_READ,
            Capability.AGENTS_MANAGE,
            Capability.PROMPTS_READ,
            Capability.PROMPTS_MANAGE,
            Capability.INTEGRATIONS_MANAGE,
            Capability.USERS_MANAGE,
        }
        assert manager_caps.isdisjoint(explicit_domain_caps)

    def test_unknown_role_has_no_capabilities(self):
        """Неизвестная роль не должна получать прав по умолчанию (fail-closed)."""
        assert get_capabilities_for_role("some_future_role") == frozenset()

    def test_every_role_capability_is_a_known_capability(self):
        """Явная защита от опечаток: значения в ROLE_CAPABILITIES — валидный enum."""
        from app.core.capabilities import ROLE_CAPABILITIES

        for role, caps in ROLE_CAPABILITIES.items():
            for cap in caps:
                assert isinstance(cap, Capability), (role, cap)


# ---------------------------------------------------------------------------
# 2. HTTP-тесты: минимум 2 tenant, обе роли, capability-проверки на backend
# ---------------------------------------------------------------------------

TENANT_A_ID = uuid4()
TENANT_B_ID = uuid4()

MANAGER_A = User(
    id=uuid4(),
    customer_id=TENANT_A_ID,
    email="manager-a@test.com",
    password_hash="hash",
    role="manager",
)

MANAGER_B = User(
    id=uuid4(),
    customer_id=TENANT_B_ID,
    email="manager-b@test.com",
    password_hash="hash",
    role="manager",
)

ADMIN_A = User(
    id=uuid4(),
    customer_id=TENANT_A_ID,
    email="admin-a@test.com",
    password_hash="hash",
    role="admin",
)


def _headers_for(user: User) -> dict:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def manager_a_headers():
    return _headers_for(MANAGER_A)


@pytest.fixture
def manager_b_headers():
    return _headers_for(MANAGER_B)


@pytest.fixture
def admin_a_headers():
    return _headers_for(ADMIN_A)


def _mock_current_user(mock_execute, user: User) -> None:
    """Настраивает мок AsyncSession.execute так, чтобы get_current_user
    вернул переданного пользователя (единственный db.execute для аутентификации)."""
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = user
    mock_execute.return_value = mock_result


@patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
class TestManagerAllowedWithinOwnTenant:
    """Manager по умолчанию может читать чаты — но только своей организации."""

    @patch("app.api.v1.routers.dialogs.ChatService")
    def test_manager_can_read_chats_in_own_tenant(
        self, mock_chat_service_cls, mock_execute, client, manager_a_headers
    ):
        _mock_current_user(mock_execute, MANAGER_A)
        mock_chat_service_cls.return_value.list_dialogs = AsyncMock(return_value=[])
        mock_chat_service_cls.return_value.count_dialogs = AsyncMock(return_value=0)

        response = client.get("/api/v1/dialogs/", headers=manager_a_headers)

        assert response.status_code == status.HTTP_200_OK
        # customer_id, с которым реально создан сервис, должен быть tenant'ом
        # менеджера из токена — а не чем-то, что можно подменить.
        called_args = mock_chat_service_cls.call_args.args
        assert called_args[1] == TENANT_A_ID

    @patch("app.api.v1.routers.dialogs.ChatService")
    def test_manager_b_stays_scoped_to_own_tenant(
        self, mock_chat_service_cls, mock_execute, client, manager_b_headers
    ):
        """Второй tenant с менеджером — доказывает, что это не совпадение
        для одного конкретного пользователя, а общее поведение."""
        _mock_current_user(mock_execute, MANAGER_B)
        mock_chat_service_cls.return_value.list_dialogs = AsyncMock(return_value=[])
        mock_chat_service_cls.return_value.count_dialogs = AsyncMock(return_value=0)

        response = client.get("/api/v1/dialogs/", headers=manager_b_headers)

        assert response.status_code == status.HTTP_200_OK
        called_args = mock_chat_service_cls.call_args.args
        assert called_args[1] == TENANT_B_ID


@patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
class TestManagerForbiddenOutsideBaseline:
    """Agents/Prompts/Integrations по умолчанию НЕ входят в права Manager."""

    def test_manager_forbidden_from_agents_read(
        self, mock_execute, client, manager_a_headers
    ):
        _mock_current_user(mock_execute, MANAGER_A)
        response = client.get("/api/v1/agents/", headers=manager_a_headers)
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "agents.read" in response.json()["detail"]

    def test_manager_forbidden_from_prompts_read(
        self, mock_execute, client, manager_a_headers
    ):
        _mock_current_user(mock_execute, MANAGER_A)
        response = client.get("/api/v1/prompt-templates/", headers=manager_a_headers)
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "prompts.read" in response.json()["detail"]

    def test_manager_forbidden_from_integrations_manage(
        self, mock_execute, client, manager_a_headers
    ):
        _mock_current_user(mock_execute, MANAGER_A)
        response = client.get(
            "/api/v1/llm-provider-configs/", headers=manager_a_headers
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "integrations.manage" in response.json()["detail"]


@patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
class TestAdminHasFullAccess:
    """Admin (все capabilities) может то, что запрещено Manager."""

    def test_admin_can_read_agents(self, mock_execute, client, admin_a_headers):
        _mock_current_user(mock_execute, ADMIN_A)
        response = client.get("/api/v1/agents/", headers=admin_a_headers)
        assert response.status_code == status.HTTP_200_OK


@patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
class TestCustomerIdCannotBeSpoofed:
    """customer_id для tenant isolation берётся только из авторизации."""

    @patch("app.api.v1.routers.dialogs.ChatService")
    def test_manager_x_tenant_header_is_ignored(
        self, mock_chat_service_cls, mock_execute, client, manager_a_headers
    ):
        """Manager из tenant A пытается заголовком X-Tenant-ID подменить
        tenant на B — сервис всё равно должен быть создан с TENANT_A_ID."""
        _mock_current_user(mock_execute, MANAGER_A)
        mock_chat_service_cls.return_value.list_dialogs = AsyncMock(return_value=[])
        mock_chat_service_cls.return_value.count_dialogs = AsyncMock(return_value=0)

        headers = {**manager_a_headers, "X-Tenant-ID": str(TENANT_B_ID)}
        response = client.get("/api/v1/dialogs/", headers=headers)

        assert response.status_code == status.HTTP_200_OK
        called_args = mock_chat_service_cls.call_args.args
        assert called_args[1] == TENANT_A_ID
        assert called_args[1] != TENANT_B_ID

    @patch("app.api.v1.routers.dialogs.ChatService")
    def test_admin_can_switch_tenant_via_header_explicitly(
        self, mock_chat_service_cls, mock_execute, client, admin_a_headers
    ):
        """В отличие от Manager, Admin МОЖЕТ явно переключить tenant —
        но только через X-Tenant-ID (не query/body/path), и только если
        такая организация существует."""
        _mock_current_user(mock_execute, ADMIN_A)
        mock_chat_service_cls.return_value.list_dialogs = AsyncMock(return_value=[])
        mock_chat_service_cls.return_value.count_dialogs = AsyncMock(return_value=0)

        with patch(
            "app.services.customer_account.CustomerAccountService.get",
            new_callable=AsyncMock,
            return_value=MagicMock(id=TENANT_B_ID),
        ):
            headers = {**admin_a_headers, "X-Tenant-ID": str(TENANT_B_ID)}
            response = client.get("/api/v1/dialogs/", headers=headers)

        assert response.status_code == status.HTTP_200_OK
        called_args = mock_chat_service_cls.call_args.args
        assert called_args[1] == TENANT_B_ID
