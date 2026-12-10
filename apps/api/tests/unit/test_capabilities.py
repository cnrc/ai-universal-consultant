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
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import status

from app.core.capabilities import (
    ADMIN_ROLE,
    MANAGER_ROLE,
    Capability,
    get_capabilities_for_role,
)
from app.core.security import create_access_token
from app.models.phase2 import User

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


class TestFrontendCapabilityParity:
    """Backend — единственный источник правды (см. app/core/capabilities.py).

    Frontend (apps/admin/src/shared/lib/capabilities.ts) держит
    ЗЕРКАЛО этого списка для UI-проверок. Этот тест не даёт двум
    копиям разойтись молча: если на backend добавили/переименовали
    capability, а на frontend забыли — тест падает здесь, а не
    превращается в баг вида "пункт меню не появился/не спрятался".

    Namespace-константа во frontend-файле (в отличие от значений
    самих capabilities) специально не сравнивается — важно только
    множество СТРОКОВЫХ значений, потому что именно строки летают
    между backend и frontend через /auth/me.
    """

    @classmethod
    def _frontend_capabilities_path(cls) -> Path:
        """Путь к apps/admin/src/shared/lib/capabilities.ts.

        Ищем, поднимаясь от файла теста вверх, а не по фиксированной
        глубине parents[N]: глубина зависит от окружения (монорепо
        apps/api/tests/unit vs backend-контейнер /app/tests/unit), а
        IndexError при импорте роняет collection целиком — до skip
        в тесте дело бы просто не дошло.
        """
        here = Path(__file__).resolve()
        relative = Path("apps/admin/src/shared/lib/capabilities.ts")
        for ancestor in here.parents:
            candidate = ancestor / relative
            if candidate.is_file():
                return candidate
        # Файла нет ни над одним предком (например, в backend-контейнере
        # смонтирован только apps/api) — возвращаем несуществующий путь,
        # чтобы тест ушёл в pytest.skip, а не упал.
        return here.parent / relative

    def _read_frontend_capability_values(self, path: Path) -> set[str]:
        import re

        content = path.read_text(encoding="utf-8")
        # Значения capability всегда вида "domain.action" в одинарных кавычках.
        return set(re.findall(r"'([a-z_]+\.[a-z_]+)'", content))

    def test_frontend_capabilities_match_backend_exactly(self):
        frontend_path = self._frontend_capabilities_path()
        if not frontend_path.is_file():
            # Тест сравнивает файлы ДВУХ приложений монорепо и рассчитан на
            # запуск там, где оба лежат рядом на одной файловой системе
            # (так уже сделано в CI: job backend-tests гоняет pytest на
            # голом раннере после actions/checkout всего репозитория —
            # см. .github/workflows/ci.yml, job "backend-tests").
            #
            # Backend-контейнер в docker-compose.yml монтирует ТОЛЬКО
            # ./apps/api:/app — apps/admin там физически недоступен. Если
            # тесты запускают внутри этого контейнера (например,
            # `docker compose exec backend pytest`), файла не будет — это
            # не расхождение capabilities, а просто другое окружение.
            # Поэтому здесь skip с понятной причиной, а не fail.
            pytest.skip(
                "apps/admin недоступен в этом окружении (например, тесты "
                "запущены внутри backend-контейнера, где смонтирован "
                "только apps/api) — parity проверяется в CI job "
                "'backend-tests', который гоняет pytest на полном "
                "чекауте репозитория."
            )

        backend_values = {c.value for c in Capability}
        frontend_values = self._read_frontend_capability_values(frontend_path)

        missing_on_frontend = backend_values - frontend_values
        extra_on_frontend = frontend_values - backend_values

        assert not missing_on_frontend and not extra_on_frontend, (
            f"Расхождение backend Capability <-> frontend CAPABILITIES.\n"
            f"Есть на backend, нет на frontend: {sorted(missing_on_frontend)}\n"
            f"Есть на frontend, нет на backend: {sorted(extra_on_frontend)}\n"
            "Поправь apps/admin/src/shared/lib/capabilities.ts."
        )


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

    def test_manager_cannot_update_other_tenant_via_path(
        self, mock_execute, client, manager_a_headers
    ):
        """customer_id в PATH не даёт доступа к чужому tenant.

        Manager tenant A пытается обновить организацию через
        PATCH /customers/{tenant_B_id} — ID подставлен прямо в URL.
        effective_customer_id для Manager всегда берётся из JWT (tenant A),
        поэтому запрос должен быть отклонён ДО обращения к сервису —
        объект tenant B не должен быть даже прочитан, не то что изменён.
        """
        _mock_current_user(mock_execute, MANAGER_A)

        with patch(
            "app.services.customer_account.CustomerAccountService.update",
            new_callable=AsyncMock,
        ) as mock_update:
            response = client.patch(
                f"/api/v1/customers/{TENANT_B_ID}",
                headers=manager_a_headers,
                json={"name": "Захваченное имя"},
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        # Главное доказательство: сервис вообще не вызывался — подмена ID
        # в path блокируется до похода в БД, а не полагается на то, что
        # сервис сам где-то откажет по SQL WHERE customer_id = ...
        mock_update.assert_not_called()

    @patch("app.api.v1.routers.prices.PriceItemRepository")
    def test_manager_cannot_read_pricing_of_other_tenant_via_query(
        self, mock_repo_cls, mock_execute, client, manager_a_headers
    ):
        """customer_id в QUERY-параметре не даёт доступа к чужому tenant.

        pricing.read у Manager ЕСТЬ по умолчанию — важно убедиться, что
        сама capability не подменяет собой проверку tenant: наличие
        права на операцию не должно означать право на ЛЮБОЙ customer_id,
        переданный в запросе. Лишний query-параметр игнорируется, выборка
        идёт строго по tenant из JWT.
        """
        _mock_current_user(mock_execute, MANAGER_A)
        mock_repo_cls.return_value.list_by_customer = AsyncMock(return_value=[])

        response = client.get(
            "/api/v1/prices",
            params={"customer_id": str(TENANT_B_ID)},
            headers=manager_a_headers,
        )

        assert response.status_code == status.HTTP_200_OK
        called_args = mock_repo_cls.return_value.list_by_customer.call_args.args
        assert called_args[0] == TENANT_A_ID
        assert called_args[0] != TENANT_B_ID

    @patch("app.api.v1.routers.agent.AgentService")
    def test_admin_can_query_agents_of_another_tenant_via_query(
        self, mock_agent_service_cls, mock_execute, client, admin_a_headers
    ):
        """Единственное место, где customer_id из query ЛЕГАЛЬНО меняет
        tenant — это /agents/?customer_id=... и только для admin (см.
        явную проверку current_user.role в app.api.v1.routers.agent.list_agents,
        это сознательное исключение под конкретный use case карточек
        организаций, а не capability)."""
        _mock_current_user(mock_execute, ADMIN_A)
        mock_agent_service_cls.return_value.list = AsyncMock(return_value=[])

        response = client.get(
            "/api/v1/agents/",
            params={"customer_id": str(TENANT_B_ID)},
            headers=admin_a_headers,
        )

        assert response.status_code == status.HTTP_200_OK
        called_args = mock_agent_service_cls.call_args.args
        assert called_args[1] == TENANT_B_ID


class TestNoRequestSchemaTrustsClientSuppliedTenant:
    """Regression guard: ни одна Create/Update-схема запроса не должна
    принимать customer_id от клиента. customer_id везде должен браться
    только из авторизации (get_effective_customer_id), не из body.

    Это не снимок текущего состояния "на всякий случай" — это защита
    от будущей регрессии: если кто-то добавит customer_id в тело
    запроса (например, скопировав Response-схему как основу для нового
    Create), этот тест упадёт и укажет, где именно.
    """

    def test_no_create_or_update_schema_has_customer_id_field(self):
        import importlib
        import pkgutil

        import app.schemas

        offending: list[str] = []
        for _, module_name, _ in pkgutil.iter_modules(app.schemas.__path__):
            module = importlib.import_module(f"app.schemas.{module_name}")
            for attr_name in dir(module):
                if not (attr_name.endswith("Create") or attr_name.endswith("Update")):
                    continue
                attr = getattr(module, attr_name)
                if not (isinstance(attr, type) and hasattr(attr, "model_fields")):
                    continue
                if "customer_id" in attr.model_fields:
                    offending.append(f"{module_name}.{attr_name}")

        assert offending == [], (
            "Найдены Create/Update-схемы, принимающие customer_id из "
            f"тела запроса: {offending}. customer_id должен браться "
            "только из авторизации (get_effective_customer_id)."
        )

    def test_widget_access_request_schemas_have_no_customer_id_field(self):
        """KeyCreate/DomainCreate/DomainUpdate объявлены прямо в роутерах
        api_keys/*, а не в app.schemas — проверяем их отдельно."""
        from app.api.v1.routers.api_keys.domains import DomainCreate, DomainUpdate
        from app.api.v1.routers.api_keys.keys import KeyCreate

        for schema in (KeyCreate, DomainCreate, DomainUpdate):
            assert "customer_id" not in schema.model_fields, schema.__name__
