"""Жизненный цикл Manager на реальной БД (не mock).

Покрывает критерии приёмки задачи:
- организация создаётся вместе с первым Manager, Manager связан с ней;
- одноразовый invite: токен не хранится в открытом виде, срок жизни,
  повторное использование и отозванные ссылки не работают;
- можно пригласить дополнительного Manager, отключить и включить доступ;
- нельзя управлять пользователем другого tenant;
- ошибка создания Manager не оставляет частично созданную организацию;
- события аудита не содержат секретов.
"""

import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event as sa_event
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.capabilities import (
    MANAGER_ROLE,
    ROLE_CAPABILITIES,
    Capability,
)
from app.core.security import create_access_token, hash_password
from app.models.phase2 import CustomerAccount, User, UserInvite
from app.repositories.user import UserInviteRepository, UserRepository
from app.schemas.customer_account import CustomerAccountCreateWithManager
from app.schemas.manager import ManagerInviteRequest
from app.services import audit as audit_module
from app.services.customer_account import CustomerAccountService
from app.services.managers import (
    InvalidManagerStateError,
    InviteInvalidError,
    ManagerService,
    accept_invite,
)
from app.services.managers.invites import InviteService
from app.services.telegram import TelegramService

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------


def _headers(user: User) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


def _tenant_headers(user: User, tenant_id: UUID) -> dict[str, str]:
    return {**_headers(user), "X-Tenant-ID": str(tenant_id)}


def _token_from_url(invite_url: str) -> str:
    fragment = urlparse(invite_url).fragment
    assert fragment.startswith("token=")
    return fragment.removeprefix("token=")


def _org_payload(name: str, email: str, **manager_extra: str) -> dict:
    return {
        "name": name,
        "first_manager": {"full_name": "Иван Петров", "email": email, **manager_extra},
    }


async def _create_org(
    session_factory: async_sessionmaker, name: str
) -> CustomerAccount:
    async with session_factory() as session:
        org = CustomerAccount(id=uuid4(), name=f"{name} {uuid4()}")
        session.add(org)
        await session.commit()
        return org


async def _create_user(
    session_factory: async_sessionmaker,
    customer_id: UUID,
    *,
    role: str = "manager",
    status: str = "active",
    email: str | None = None,
    password: str | None = PASSWORD,
    **extra,
) -> User:
    async with session_factory() as session:
        user = User(
            id=uuid4(),
            customer_id=customer_id,
            email=email or f"user-{uuid4().hex[:8]}@acme.io",
            password_hash=hash_password(password) if password else None,
            role=role,
            status=status,
            **extra,
        )
        session.add(user)
        await session.commit()
        return user


async def _get_user(session_factory: async_sessionmaker, user_id: UUID) -> User:
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user: User = result.scalar_one()
        return user


async def _count(session_factory: async_sessionmaker, model, *conditions) -> int:
    async with session_factory() as session:
        result = await session.execute(
            select(func.count()).select_from(model).where(*conditions)
        )
        return int(result.scalar_one())


@pytest.fixture
async def platform(session_factory):
    """Организация платформы с admin (integrator)."""
    org = await _create_org(session_factory, "Platform")
    admin = await _create_user(
        session_factory, org.id, role="admin", email="admin@platform.io"
    )
    return org, admin


@pytest.fixture
async def tenant_a(session_factory):
    return await _create_org(session_factory, "Tenant A")


@pytest.fixture
async def tenant_b(session_factory):
    return await _create_org(session_factory, "Tenant B")


class _AuditRecorder:
    """Подменяет логгер аудита и собирает записанные события как есть."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    def info(self, event: str, **kwargs) -> None:
        self.events.append({"event": event, **kwargs})


@pytest.fixture
def audit_log(monkeypatch) -> _AuditRecorder:
    recorder = _AuditRecorder()
    monkeypatch.setattr(audit_module, "logger", recorder)
    return recorder


def _login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )


# ---------------------------------------------------------------------------
# Организация + первый Manager
# ---------------------------------------------------------------------------


class TestCreateOrganizationWithFirstManager:
    async def test_creates_org_and_first_manager_with_invite(
        self, api_client, session_factory, platform
    ):
        _, admin = platform
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload(
                "Ромашка", "First@Romashka.IO", telegram_username="@ivan_petrov"
            ),
        )

        assert response.status_code == 201, response.text
        body = response.json()
        org_id = UUID(body["id"])
        manager = body["first_manager"]

        # Manager автоматически связан с только что созданной организацией.
        assert manager["customer_id"] == str(org_id)
        assert manager["role"] == "manager"
        assert manager["status"] == "invited"
        assert manager["email"] == "first@romashka.io"
        assert manager["full_name"] == "Иван Петров"
        assert manager["telegram_username"] == "ivan_petrov"
        assert manager["telegram_link_status"] == "pending"

        # Постоянный пароль не выдаётся, секретов в ответе нет.
        assert "password" not in response.text.lower()
        assert "token_hash" not in response.text

        db_user = await _get_user(session_factory, UUID(manager["id"]))
        assert db_user.customer_id == org_id
        assert db_user.password_hash is None

    async def test_invite_token_is_never_stored_in_plain_text(
        self, api_client, session_factory, platform
    ):
        _, admin = platform
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload("Хэш-тест", "hash@acme.io"),
        )
        assert response.status_code == 201
        invite = response.json()["invite"]
        token = _token_from_url(invite["invite_url"])

        async with session_factory() as session:
            stored = (await session.execute(select(UserInvite))).scalars().all()
            assert len(stored) == 1
            assert stored[0].token_hash == hashlib.sha256(token.encode()).hexdigest()
            assert token not in stored[0].token_hash

            # Открытого токена нет ни в одной колонке ни одной строки user_invite.
            row_dump = await session.execute(text("SELECT t::text FROM user_invite t"))
            assert all(token not in row[0] for row in row_dump)
            user_dump = await session.execute(text('SELECT t::text FROM "user" t'))
            assert all(token not in row[0] for row in user_dump)

    async def test_invite_has_expiry(self, api_client, session_factory, platform):
        _, admin = platform
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload("Срок", "ttl@acme.io"),
        )
        expires_at = datetime.fromisoformat(response.json()["invite"]["expires_at"])
        delta = expires_at - datetime.now(timezone.utc)
        assert timedelta(hours=71) < delta <= timedelta(hours=72)

    async def test_first_manager_is_required(self, api_client, platform):
        _, admin = platform
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json={"name": "Без менеджера"},
        )
        assert response.status_code == 422

    @pytest.mark.parametrize(
        "manager",
        [
            {"full_name": "Иван", "email": "not-an-email"},
            {"full_name": "   ", "email": "ok@acme.io"},
            {"full_name": "Иван", "email": "ok@acme.io", "telegram_username": "a b"},
            {"full_name": "Иван", "email": "ok@acme.io", "telegram_username": "abc"},
        ],
    )
    async def test_manager_fields_are_validated(
        self, api_client, session_factory, platform, manager
    ):
        _, admin = platform
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json={"name": "Валидация", "first_manager": manager},
        )
        assert response.status_code == 422
        assert (
            await _count(
                session_factory, CustomerAccount, CustomerAccount.name == "Валидация"
            )
            == 0
        )

    async def test_email_taken_rolls_back_whole_organization(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        await _create_user(session_factory, tenant_a.id, email="busy@acme.io")

        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload("Не должна создаться", "BUSY@acme.io"),
        )

        assert response.status_code == 409
        assert (
            await _count(
                session_factory,
                CustomerAccount,
                CustomerAccount.name == "Не должна создаться",
            )
            == 0
        )

    async def test_duplicate_organization_name_is_conflict(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        users_before = await _count(session_factory, User)

        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload(tenant_a.name, "dup-name@acme.io"),
        )

        assert response.status_code == 409
        assert await _count(session_factory, User) == users_before

    async def test_failure_while_creating_manager_leaves_no_partial_org(
        self, session_factory, monkeypatch
    ):
        """Сбой ПОСЛЕ вставки организации и Manager (на выдаче invite)
        откатывает всё: ни организации, ни пользователя."""

        async def _boom(self, user, created_by):
            raise RuntimeError("сбой выдачи приглашения")

        monkeypatch.setattr(InviteService, "issue", _boom)

        async with session_factory() as session:
            service = CustomerAccountService(session)
            with pytest.raises(RuntimeError):
                await service.create_with_first_manager(
                    CustomerAccountCreateWithManager(
                        name="Полуготовая организация",
                        first_manager=ManagerInviteRequest(
                            full_name="Иван", email="half@acme.io"
                        ),
                    )
                )

        assert (
            await _count(
                session_factory,
                CustomerAccount,
                CustomerAccount.name == "Полуготовая организация",
            )
            == 0
        )
        assert await _count(session_factory, User, User.email == "half@acme.io") == 0
        assert await _count(session_factory, UserInvite) == 0

    async def test_organization_with_manager_and_invite_can_be_deleted(
        self, api_client, session_factory, platform
    ):
        """Каждая организация теперь создаётся с сотрудником и invite —
        удаление не должно падать на их внешних ключах."""
        _, admin = platform
        created = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload("Удаляемая", "gone@acme.io"),
        )
        org_id = UUID(created.json()["id"])

        deleted = api_client.delete(
            f"/api/v1/customers/{org_id}", headers=_tenant_headers(admin, org_id)
        )

        assert deleted.status_code == 204
        assert await _count(session_factory, User, User.customer_id == org_id) == 0
        assert await _count(session_factory, UserInvite) == 0

    async def test_only_admin_can_create_organization(
        self, api_client, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)
        response = api_client.post(
            "/api/v1/customers/",
            headers=_headers(manager),
            json=_org_payload("Чужая", "x@acme.io"),
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Принятие приглашения
# ---------------------------------------------------------------------------


async def _invite_via_api(
    api_client: TestClient, admin: User, org: CustomerAccount, email: str
):
    response = api_client.post(
        "/api/v1/managers/invite",
        headers=_tenant_headers(admin, org.id),
        json={"full_name": "Мария Смирнова", "email": email},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body["manager"], _token_from_url(body["invite"]["invite_url"])


class TestAcceptInvite:
    async def test_full_flow_invite_accept_login(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager, token = await _invite_via_api(
            api_client, admin, tenant_a, "maria@acme.io"
        )

        # До принятия приглашения войти нельзя.
        assert _login(api_client, "maria@acme.io", PASSWORD).status_code == 401

        accepted = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": PASSWORD}
        )
        assert accepted.status_code == 200, accepted.text
        # JWT при принятии не выдаётся: вход — обычным способом.
        assert "access_token" not in accepted.text

        db_user = await _get_user(session_factory, UUID(manager["id"]))
        assert db_user.status == "active"
        assert db_user.password_hash and db_user.password_hash != PASSWORD

        login = _login(api_client, "MARIA@acme.io", PASSWORD)  # без учёта регистра
        assert login.status_code == 200
        me = api_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json()["customer_id"] == str(tenant_a.id)

    async def test_invite_is_single_use(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        _, token = await _invite_via_api(api_client, admin, tenant_a, "once@acme.io")

        first = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": PASSWORD}
        )
        second = api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": token, "password": "another-password-123"},
        )

        assert first.status_code == 200
        assert second.status_code == 400
        # Пароль остался прежним: повторное использование его не перезаписало.
        assert _login(api_client, "once@acme.io", PASSWORD).status_code == 200
        assert (
            _login(api_client, "once@acme.io", "another-password-123").status_code
            == 401
        )

    async def test_one_link_activates_exactly_one_manager(
        self, api_client, session_factory, platform, tenant_a
    ):
        """Ссылка привязана к одному пользователю: принятие не создаёт
        аккаунтов, чужие приглашённые не затрагиваются, повтор отклоняется."""
        _, admin = platform
        first, first_token = await _invite_via_api(
            api_client, admin, tenant_a, "one@acme.io"
        )
        second, _ = await _invite_via_api(api_client, admin, tenant_a, "two@acme.io")
        users_before = await _count(session_factory, User)

        for password in (PASSWORD, "another-password-123", "third-password-456"):
            api_client.post(
                "/api/v1/auth/invite/accept",
                json={"token": first_token, "password": password},
            )

        assert await _count(session_factory, User) == users_before
        assert (await _get_user(session_factory, UUID(first["id"]))).status == "active"
        untouched = await _get_user(session_factory, UUID(second["id"]))
        assert untouched.status == "invited" and untouched.password_hash is None

    async def test_expired_invite_is_rejected(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager, token = await _invite_via_api(
            api_client, admin, tenant_a, "late@acme.io"
        )
        async with session_factory() as session:
            await session.execute(
                text(
                    "UPDATE user_invite SET expires_at = now() - interval '1 minute' "
                    "WHERE user_id = :uid"
                ),
                {"uid": manager["id"]},
            )
            await session.commit()

        response = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": PASSWORD}
        )

        assert response.status_code == 400
        db_user = await _get_user(session_factory, UUID(manager["id"]))
        assert db_user.status == "invited" and db_user.password_hash is None

    async def test_unknown_token_gets_same_error_as_expired(self, api_client, platform):
        response = api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": "x" * 43, "password": PASSWORD},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Приглашение недействительно или истекло"

    async def test_short_password_is_rejected_and_invite_stays_usable(
        self, api_client, platform, tenant_a
    ):
        _, admin = platform
        _, token = await _invite_via_api(api_client, admin, tenant_a, "short@acme.io")

        weak = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": "short"}
        )
        assert weak.status_code == 422

        ok = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": PASSWORD}
        )
        assert ok.status_code == 200

    async def test_password_equal_to_email_is_rejected(
        self, api_client, platform, tenant_a
    ):
        _, admin = platform
        _, token = await _invite_via_api(
            api_client, admin, tenant_a, "same-pass@acme.io"
        )
        response = api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": token, "password": "same-pass@acme.io"},
        )
        assert response.status_code == 400

    async def test_concurrent_accepts_with_one_token_succeed_only_once(
        self, session_factory, tenant_a
    ):
        async with session_factory() as session:
            _, issued, _ = await ManagerService(
                session, tenant_a.id
            ).stage_invited_manager(
                ManagerInviteRequest(full_name="Гонка", email="race@acme.io")
            )
            await session.commit()

        async def _attempt(password: str):
            async with session_factory() as session:
                try:
                    await accept_invite(session, issued.token, password)
                    return "ok"
                except InviteInvalidError:
                    return "rejected"

        results = await asyncio.gather(
            _attempt("first-password-123"), _attempt("second-password-456")
        )

        assert sorted(results) == ["ok", "rejected"]

    async def test_invite_row_cannot_point_to_user_of_another_tenant(
        self, session_factory, tenant_a, tenant_b
    ):
        """Составной FK (customer_id, user_id): приглашение физически не
        может ссылаться на пользователя другого tenant."""
        user_b = await _create_user(
            session_factory, tenant_b.id, status="invited", password=None
        )
        async with session_factory() as session:
            session.add(
                UserInvite(
                    customer_id=tenant_a.id,  # чужой tenant для user_b
                    user_id=user_b.id,
                    token_hash="0" * 64,
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            )
            with pytest.raises(Exception, match="fk_user_invite_customer_user"):
                await session.commit()


# ---------------------------------------------------------------------------
# API управления Managers
# ---------------------------------------------------------------------------


class TestManagersApi:
    async def test_list_returns_only_users_of_effective_tenant(
        self, api_client, session_factory, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        in_a = await _create_user(session_factory, tenant_a.id, email="a1@acme.io")
        await _create_user(session_factory, tenant_b.id, email="b1@acme.io")

        response = api_client.get(
            "/api/v1/managers/", headers=_tenant_headers(admin, tenant_a.id)
        )

        assert response.status_code == 200
        items = response.json()
        assert [m["id"] for m in items] == [str(in_a.id)]
        assert all(m["customer_id"] == str(tenant_a.id) for m in items)
        assert "password_hash" not in response.text

    async def test_invite_additional_manager_is_linked_to_effective_tenant(
        self, api_client, session_factory, platform, tenant_a
    ):
        platform_org, admin = platform
        manager, _ = await _invite_via_api(api_client, admin, tenant_a, "extra@acme.io")

        # Не в организации admin'а платформы, а в выбранной через X-Tenant-ID.
        assert manager["customer_id"] == str(tenant_a.id)
        assert manager["customer_id"] != str(platform_org.id)
        assert manager["status"] == "invited"
        assert manager["role"] == "manager"

    async def test_body_cannot_override_customer_or_role(
        self, api_client, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        response = api_client.post(
            "/api/v1/managers/invite",
            headers=_tenant_headers(admin, tenant_a.id),
            json={
                "full_name": "Хитрый",
                "email": "sneaky@acme.io",
                "customer_id": str(tenant_b.id),
                "role": "admin",
            },
        )
        assert response.status_code == 201
        manager = response.json()["manager"]
        assert manager["customer_id"] == str(tenant_a.id)
        assert manager["role"] == "manager"

    async def test_email_is_globally_unique_case_insensitive(
        self, api_client, session_factory, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        await _create_user(session_factory, tenant_b.id, email="taken@acme.io")

        response = api_client.post(
            "/api/v1/managers/invite",
            headers=_tenant_headers(admin, tenant_a.id),
            json={"full_name": "Дубль", "email": "Taken@Acme.io"},
        )
        assert response.status_code == 409

    async def test_resend_invalidates_previous_link(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager, old_token = await _invite_via_api(
            api_client, admin, tenant_a, "resend@acme.io"
        )

        resent = api_client.post(
            f"/api/v1/managers/{manager['id']}/resend-invite",
            headers=_tenant_headers(admin, tenant_a.id),
        )
        assert resent.status_code == 200
        new_token = _token_from_url(resent.json()["invite"]["invite_url"])
        assert new_token != old_token

        old_attempt = api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": old_token, "password": PASSWORD},
        )
        assert old_attempt.status_code == 400

        # Живое приглашение у пользователя ровно одно.
        assert (
            await _count(
                session_factory,
                UserInvite,
                UserInvite.user_id == UUID(manager["id"]),
                UserInvite.used_at.is_(None),
                UserInvite.revoked_at.is_(None),
            )
            == 1
        )
        new_attempt = api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": new_token, "password": PASSWORD},
        )
        assert new_attempt.status_code == 200

    async def test_resend_is_only_for_users_who_have_not_accepted(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        active = await _create_user(session_factory, tenant_a.id)
        response = api_client.post(
            f"/api/v1/managers/{active.id}/resend-invite",
            headers=_tenant_headers(admin, tenant_a.id),
        )
        assert response.status_code == 409

    async def test_update_profile(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager, _ = await _invite_via_api(api_client, admin, tenant_a, "prof@acme.io")
        url = f"/api/v1/managers/{manager['id']}"
        headers = _tenant_headers(admin, tenant_a.id)

        updated = api_client.patch(
            url,
            headers=headers,
            json={"full_name": "  Мария Иванова ", "telegram_username": "@maria_iv"},
        )
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert body["full_name"] == "Мария Иванова"
        assert body["telegram_username"] == "maria_iv"
        assert body["telegram_link_status"] == "pending"

        cleared = api_client.patch(
            url, headers=headers, json={"telegram_username": None}
        )
        assert cleared.status_code == 200
        assert cleared.json()["telegram_username"] is None
        assert cleared.json()["telegram_link_status"] == "unlinked"
        assert cleared.json()["full_name"] == "Мария Иванова"  # не тронуто

    async def test_profile_update_cannot_change_email_or_role_or_status(
        self, api_client, platform, tenant_a
    ):
        _, admin = platform
        manager, _ = await _invite_via_api(api_client, admin, tenant_a, "fixed@acme.io")
        for forbidden in (
            {"email": "new@acme.io"},
            {"role": "admin"},
            {"status": "active"},
        ):
            response = api_client.patch(
                f"/api/v1/managers/{manager['id']}",
                headers=_tenant_headers(admin, tenant_a.id),
                json=forbidden,
            )
            assert response.status_code == 422, forbidden

    async def test_changing_username_keeps_confirmed_telegram_link(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        linked = await _create_user(
            session_factory,
            tenant_a.id,
            telegram_user_id=123456789,
            telegram_link_status="linked",
        )
        response = api_client.patch(
            f"/api/v1/managers/{linked.id}",
            headers=_tenant_headers(admin, tenant_a.id),
            json={"telegram_username": "new_contact"},
        )
        assert response.status_code == 200
        assert response.json()["telegram_link_status"] == "linked"
        db_user = await _get_user(session_factory, linked.id)
        assert db_user.telegram_user_id == 123456789

    async def test_disable_blocks_login_and_existing_tokens_then_enable_restores(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        target = await _create_user(session_factory, tenant_a.id, email="dis@acme.io")
        admin_headers = _tenant_headers(admin, tenant_a.id)

        # Токен, выданный ДО отключения.
        old_login = _login(api_client, "dis@acme.io")
        assert old_login.status_code == 200
        old_headers = {"Authorization": f"Bearer {old_login.json()['access_token']}"}
        assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 200

        disabled = api_client.post(
            f"/api/v1/managers/{target.id}/disable", headers=admin_headers
        )
        assert disabled.status_code == 200
        assert disabled.json()["status"] == "disabled"

        # Новый JWT не выдаётся (с верным паролем), старый не принимается.
        assert _login(api_client, "dis@acme.io").status_code == 403
        assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
        # И защищённые эндпоинты бизнес-логики тоже закрыты.
        assert api_client.get("/api/v1/prices/", headers=old_headers).status_code == 401

        enabled = api_client.post(
            f"/api/v1/managers/{target.id}/enable", headers=admin_headers
        )
        assert enabled.status_code == 200
        assert enabled.json()["status"] == "active"

        assert _login(api_client, "dis@acme.io").status_code == 200
        assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 200

    async def test_disable_and_enable_are_idempotent(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        target = await _create_user(session_factory, tenant_a.id)
        headers = _tenant_headers(admin, tenant_a.id)
        for _ in range(2):
            assert (
                api_client.post(
                    f"/api/v1/managers/{target.id}/disable", headers=headers
                ).json()["status"]
                == "disabled"
            )
        for _ in range(2):
            assert (
                api_client.post(
                    f"/api/v1/managers/{target.id}/enable", headers=headers
                ).json()["status"]
                == "active"
            )

    async def test_disabling_invited_manager_kills_link_and_reenable_needs_new_invite(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager, token = await _invite_via_api(
            api_client, admin, tenant_a, "never@acme.io"
        )
        headers = _tenant_headers(admin, tenant_a.id)

        api_client.post(f"/api/v1/managers/{manager['id']}/disable", headers=headers)
        accept = api_client.post(
            "/api/v1/auth/invite/accept", json={"token": token, "password": PASSWORD}
        )
        assert accept.status_code == 400  # ссылка отключённого не работает

        enabled = api_client.post(
            f"/api/v1/managers/{manager['id']}/enable", headers=headers
        )
        # Пароля нет -> снова invited (а не active без пароля).
        assert enabled.json()["status"] == "invited"

        resent = api_client.post(
            f"/api/v1/managers/{manager['id']}/resend-invite", headers=headers
        )
        assert resent.status_code == 200

    async def test_cannot_disable_self(self, api_client, platform):
        platform_org, admin = platform
        headers = _tenant_headers(admin, platform_org.id)
        assert (
            api_client.post(
                f"/api/v1/managers/{admin.id}/disable", headers=headers
            ).status_code
            == 403
        )

    @pytest.mark.parametrize(
        "method,path",
        [("patch", "{id}/role"), ("put", "{id}/role"), ("post", "{id}/role")],
    )
    async def test_role_endpoint_does_not_exist(
        self, api_client, session_factory, platform, tenant_a, method, path
    ):
        """Регрессия: смены роли нет вообще — ни одним HTTP-методом. Роль
        admin в системе глобальная (доступ ко ВСЕМ организациям, см.
        require_admin / get_effective_customer_id), поэтому self-service
        управление ролью сотрудника через Managers API не предоставляется
        в принципе, а не только ограничено до безопасного подмножества."""
        _, admin = platform
        manager = await _create_user(session_factory, tenant_a.id, role="manager")

        response = getattr(api_client, method)(
            f"/api/v1/managers/{path.format(id=manager.id)}",
            headers=_tenant_headers(admin, tenant_a.id),
            json={"role": "admin"},
        )

        assert response.status_code in (404, 405)
        assert (await _get_user(session_factory, manager.id)).role == "manager"

    async def test_manager_without_capability_gets_403_everywhere(
        self, api_client, session_factory, tenant_a
    ):
        manager = await _create_user(session_factory, tenant_a.id)
        other = await _create_user(session_factory, tenant_a.id)
        headers = _headers(manager)
        target = f"/api/v1/managers/{other.id}"

        calls = [
            api_client.get("/api/v1/managers/", headers=headers),
            api_client.post(
                "/api/v1/managers/invite",
                headers=headers,
                json={"full_name": "X", "email": "x@acme.io"},
            ),
            api_client.post(f"{target}/resend-invite", headers=headers),
            api_client.patch(target, headers=headers, json={"full_name": "Y"}),
            api_client.post(f"{target}/disable", headers=headers),
            api_client.post(f"{target}/enable", headers=headers),
        ]
        assert [c.status_code for c in calls] == [403] * len(calls)


class TestAdminKeepsFullAccess:
    """Регрессия: admin платформы после изменений видит и делает всё, что
    и раньше (организации, tenant switching, все capabilities)."""

    async def test_admin_has_every_capability_including_new_ones(
        self, api_client, platform
    ):
        _, admin = platform
        me = api_client.get("/api/v1/auth/me", headers=_headers(admin))
        assert me.status_code == 200
        assert set(me.json()["capabilities"]) == {c.value for c in Capability}
        assert "users.manage" in me.json()["capabilities"]

    async def test_admin_sees_all_organizations_and_can_switch_tenant(
        self, api_client, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        listed = api_client.get("/api/v1/customers/", headers=_headers(admin))
        assert listed.status_code == 200
        ids = {c["id"] for c in listed.json()}
        assert {str(tenant_a.id), str(tenant_b.id)} <= ids

        for tenant in (tenant_a, tenant_b):
            assert (
                api_client.get(
                    f"/api/v1/customers/{tenant.id}",
                    headers=_tenant_headers(admin, tenant.id),
                ).status_code
                == 200
            )
            assert (
                api_client.get(
                    "/api/v1/agents/", headers=_tenant_headers(admin, tenant.id)
                ).status_code
                == 200
            )

    async def test_existing_admin_without_new_columns_data_can_log_in(
        self, api_client, session_factory, platform
    ):
        """Пользователь, созданный «по-старому» (без full_name/status
        явно), — active и входит как раньше."""
        _, admin = platform
        assert admin.status == "active"
        assert _login(api_client, "ADMIN@platform.io").status_code == 200


# ---------------------------------------------------------------------------
# Изоляция tenant
# ---------------------------------------------------------------------------


class TestTenantIsolation:
    async def test_cannot_manage_user_of_another_tenant(
        self, api_client, session_factory, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        victim = await _create_user(
            session_factory, tenant_b.id, email="victim@acme.io", full_name="Жертва"
        )
        # Admin «находится» в tenant A и пытается трогать пользователя из B.
        headers = _tenant_headers(admin, tenant_a.id)
        url = f"/api/v1/managers/{victim.id}"

        attempts = [
            api_client.patch(url, headers=headers, json={"full_name": "Взломан"}),
            api_client.post(f"{url}/disable", headers=headers),
            api_client.post(f"{url}/enable", headers=headers),
            api_client.post(f"{url}/resend-invite", headers=headers),
        ]

        # 404, а не 403: существование чужого пользователя не раскрывается.
        assert [a.status_code for a in attempts] == [404] * len(attempts)
        # Главное доказательство — состояние в БД не изменилось.
        after = await _get_user(session_factory, victim.id)
        assert (after.full_name, after.status, after.role) == (
            "Жертва",
            "active",
            "manager",
        )

    async def test_manager_cannot_reach_other_tenant_even_with_header_or_body(
        self, api_client, session_factory, tenant_a, tenant_b, monkeypatch
    ):
        monkeypatch.setitem(
            ROLE_CAPABILITIES,
            MANAGER_ROLE,
            ROLE_CAPABILITIES[MANAGER_ROLE] | {Capability.USERS_MANAGE},
        )
        lead_a = await _create_user(session_factory, tenant_a.id)
        victim = await _create_user(session_factory, tenant_b.id, email="v2@acme.io")

        # X-Tenant-ID для не-admin игнорируется: виден только свой tenant.
        listed = api_client.get(
            "/api/v1/managers/", headers=_tenant_headers(lead_a, tenant_b.id)
        )
        assert listed.status_code == 200
        assert {m["id"] for m in listed.json()} == {str(lead_a.id)}

        disable = api_client.post(
            f"/api/v1/managers/{victim.id}/disable",
            headers=_tenant_headers(lead_a, tenant_b.id),
        )
        assert disable.status_code == 404
        assert (await _get_user(session_factory, victim.id)).status == "active"

    async def test_invite_rows_cannot_cross_tenants_via_api(
        self, api_client, session_factory, platform, tenant_a, tenant_b
    ):
        _, admin = platform
        manager_b, _ = await _invite_via_api(
            api_client, admin, tenant_b, "onlyb@acme.io"
        )

        response = api_client.post(
            f"/api/v1/managers/{manager_b['id']}/resend-invite",
            headers=_tenant_headers(admin, tenant_a.id),
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Telegram-состояние
# ---------------------------------------------------------------------------


class TestTelegramState:
    async def test_new_manager_without_contact_is_unlinked(
        self, api_client, platform, tenant_a
    ):
        _, admin = platform
        manager, _ = await _invite_via_api(api_client, admin, tenant_a, "tg0@acme.io")
        assert manager["telegram_username"] is None
        assert manager["telegram_link_status"] == "unlinked"
        assert manager["telegram_linked_at"] is None

    async def test_disabled_manager_is_not_recognized_by_telegram_bot(
        self, session_factory, tenant_a
    ):
        active = await _create_user(session_factory, tenant_a.id, telegram_user_id=1001)
        disabled = await _create_user(
            session_factory, tenant_a.id, status="disabled", telegram_user_id=1002
        )

        async with session_factory() as session:
            service = TelegramService(session)
            found_active = await service._get_manager_by_telegram_user_id(
                1001, tenant_a.id
            )
            found_disabled = await service._get_manager_by_telegram_user_id(
                1002, tenant_a.id
            )

        assert found_active is not None and found_active.id == active.id
        assert found_disabled is None
        assert disabled.status == "disabled"


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


class TestAuditEvents:
    async def test_lifecycle_emits_audit_events_without_secrets_or_pii(
        self, api_client, session_factory, platform, audit_log
    ):
        _, admin = platform
        created = api_client.post(
            "/api/v1/customers/",
            headers=_headers(admin),
            json=_org_payload(
                "Аудит", "audit-me@acme.io", telegram_username="audit_user"
            ),
        )
        body = created.json()
        token = _token_from_url(body["invite"]["invite_url"])
        manager_id = body["first_manager"]["id"]
        org_id = body["id"]
        headers = _tenant_headers(admin, UUID(org_id))

        api_client.post(f"/api/v1/managers/{manager_id}/resend-invite", headers=headers)
        resent_token = _token_from_url(
            api_client.post(
                f"/api/v1/managers/{manager_id}/resend-invite", headers=headers
            ).json()["invite"]["invite_url"]
        )
        api_client.post(
            "/api/v1/auth/invite/accept",
            json={"token": resent_token, "password": PASSWORD},
        )
        api_client.patch(
            f"/api/v1/managers/{manager_id}",
            headers=headers,
            json={"full_name": "Новое Имя"},
        )
        api_client.post(f"/api/v1/managers/{manager_id}/disable", headers=headers)
        api_client.post(f"/api/v1/managers/{manager_id}/enable", headers=headers)

        audit = [e for e in audit_log.events if e["event"] == "audit_event"]
        actions = [e["user_action"] for e in audit]
        assert actions == [
            "organization.created",
            "manager.created",
            "manager.invite_issued",
            "manager.invite_resent",
            "manager.invite_resent",
            "manager.invite_accepted",
            "manager.profile_updated",
            "manager.disabled",
            "manager.enabled",
        ]

        for event in audit:
            assert event["customer_id"] == org_id
            assert event["entity_type"] in {"customer_account", "user"}
            assert event["entity_id"]

        # Кто действовал: admin для админских операций, сам пользователь —
        # для принятия приглашения.
        by_action = {e["user_action"]: e for e in audit}
        assert by_action["manager.created"]["actor_user_id"] == str(admin.id)
        assert by_action["manager.invite_accepted"]["actor_user_id"] == manager_id
        assert by_action["manager.profile_updated"]["payload"] == {
            "changed_fields": ["full_name"]
        }

        # Ни секретов, ни персональных данных нигде в событиях.
        dumped = repr(audit)
        for secret in (
            token,
            resent_token,
            PASSWORD,
            "audit-me@acme.io",
            "audit_user",
            "Новое Имя",
            "Иван Петров",
            "invite_url",
            "password_hash",
            "token_hash",
        ):
            assert secret not in dumped, secret

    async def test_no_audit_event_for_rolled_back_operation(
        self, api_client, session_factory, platform, tenant_a, audit_log
    ):
        _, admin = platform
        await _create_user(session_factory, tenant_a.id, email="exists@acme.io")
        response = api_client.post(
            "/api/v1/managers/invite",
            headers=_tenant_headers(admin, tenant_a.id),
            json={"full_name": "Дубль", "email": "exists@acme.io"},
        )
        assert response.status_code == 409
        assert audit_log.events == []


# ---------------------------------------------------------------------------
# Ревью: платформенный admin не управляется как Manager
# ---------------------------------------------------------------------------


class TestPlatformAdminIsNotManageable:
    """Admin платформы имеет доступ ко ВСЕМ организациям. Даже если его
    учётная запись лежит в том же tenant, что и Managers, операции
    жизненного цикла Managers его не затрагивают: для них он «не найден»."""

    async def test_list_excludes_platform_admins(
        self, api_client, session_factory, platform, tenant_a
    ):
        _, admin = platform
        manager = await _create_user(session_factory, tenant_a.id, email="m@acme.io")
        await _create_user(
            session_factory, tenant_a.id, role="admin", email="peer-admin@acme.io"
        )

        response = api_client.get(
            "/api/v1/managers/", headers=_tenant_headers(admin, tenant_a.id)
        )

        assert response.status_code == 200
        assert [m["id"] for m in response.json()] == [str(manager.id)]

    @pytest.mark.parametrize(
        "method,suffix,body",
        [
            ("post", "/disable", None),
            ("post", "/enable", None),
            ("post", "/resend-invite", None),
            ("patch", "", {"full_name": "Взлом"}),
        ],
    )
    async def test_other_admin_in_same_tenant_cannot_be_managed(
        self, api_client, session_factory, platform, tenant_a, method, suffix, body
    ):
        _, admin = platform
        victim = await _create_user(
            session_factory, tenant_a.id, role="admin", email="victim-admin@acme.io"
        )

        response = getattr(api_client, method)(
            f"/api/v1/managers/{victim.id}{suffix}",
            headers=_tenant_headers(admin, tenant_a.id),
            **({"json": body} if body else {}),
        )

        assert response.status_code == 404
        after = await _get_user(session_factory, victim.id)
        assert after.status == "active"
        assert after.full_name is None
        # Глобальный доступ не потерян: вход по-прежнему работает.
        assert _login(api_client, "victim-admin@acme.io").status_code == 200

    async def test_admin_cannot_disable_self_stays_forbidden(
        self, api_client, platform
    ):
        """Самоотключение — 403 и для admin, которого репозиторий Managers
        не видит (проверка выполняется до поиска)."""
        platform_org, admin = platform
        response = api_client.post(
            f"/api/v1/managers/{admin.id}/disable",
            headers=_tenant_headers(admin, platform_org.id),
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Ревью: уникальность email без учёта регистра
# ---------------------------------------------------------------------------


class TestEmailUniqueIgnoringCase:
    async def test_db_rejects_emails_differing_only_in_case(
        self, session_factory, tenant_a, tenant_b
    ):
        await _create_user(session_factory, tenant_a.id, email="User@Company.com")

        with pytest.raises(IntegrityError) as exc_info:
            # Даже в другой организации: email — глобальный логин.
            await _create_user(session_factory, tenant_b.id, email="user@company.com")

        assert "uq_user_email_lower" in str(exc_info.value.orig)

    async def test_login_is_case_insensitive_and_unambiguous(
        self, api_client, session_factory, tenant_a
    ):
        await _create_user(session_factory, tenant_a.id, email="Mixed@Company.com")

        assert _login(api_client, "mixed@company.com").status_code == 200
        assert _login(api_client, "  MIXED@COMPANY.COM ").status_code == 200

    async def test_race_on_email_returns_conflict_not_500(
        self, session_factory, tenant_a, monkeypatch
    ):
        """Проверка email_exists пройдена, но запись успели занять: уникальный
        индекс срабатывает, и это тот же понятный конфликт, а не 500."""
        from app.services.managers import EmailAlreadyRegisteredError

        await _create_user(session_factory, tenant_a.id, email="raced@acme.io")

        async def _not_seen(self, email: str) -> bool:
            return False

        monkeypatch.setattr(UserRepository, "email_exists", _not_seen)

        async with session_factory() as session:
            with pytest.raises(EmailAlreadyRegisteredError):
                await ManagerService(session, tenant_a.id).stage_invited_manager(
                    ManagerInviteRequest(full_name="Гонка", email="RACED@acme.io")
                )


# ---------------------------------------------------------------------------
# Ревью: единый порядок блокировок user -> user_invite (нет deadlock)
# ---------------------------------------------------------------------------


async def _staged_invite(session_factory, tenant, email: str):
    async with session_factory() as session:
        user, issued, _ = await ManagerService(
            session, tenant.id
        ).stage_invited_manager(ManagerInviteRequest(full_name="Гонка", email=email))
        await session.commit()
        return user, issued


async def _wait_until_blocked_on_lock(session_factory, timeout: float = 5.0) -> None:
    """Ждёт, пока какой-то запрос не встанет в ожидание блокировки строки."""
    deadline = asyncio.get_running_loop().time() + timeout
    async with session_factory() as probe:
        while asyncio.get_running_loop().time() < deadline:
            waiting = await probe.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE wait_event_type = 'Lock' AND datname = current_database()"
                )
            )
            await probe.rollback()
            if waiting.scalar_one() > 0:
                return
            await asyncio.sleep(0.05)
    raise AssertionError("accept_invite не встал в ожидание блокировки user")


class TestLockOrderingNoDeadlock:
    async def test_accept_locks_user_before_invite(self, session_factory, tenant_a):
        """accept_invite берёт FOR UPDATE на user РАНЬШЕ, чем на user_invite —
        тот же порядок, что у resend_invite и disable."""
        _, issued = await _staged_invite(session_factory, tenant_a, "order@acme.io")

        locks: list[str] = []

        def _record(conn, cursor, statement, parameters, context, executemany):
            if "FOR UPDATE" in statement:
                locks.append("user_invite" if "user_invite" in statement else "user")

        async with session_factory() as session:
            sync_engine = session.bind.sync_engine
            sa_event.listen(sync_engine, "before_cursor_execute", _record)
            try:
                await accept_invite(session, issued.token, PASSWORD)
            finally:
                sa_event.remove(sync_engine, "before_cursor_execute", _record)

        assert locks == ["user", "user_invite"]

    @pytest.mark.parametrize("competitor", ["disable", "resend"])
    async def test_accept_waiting_on_user_does_not_hold_invite_lock(
        self, session_factory, tenant_a, competitor
    ):
        """Детерминированное воспроизведение гонки.

        «Конкурент» (disable / resend_invite) уже держит блокировку user и
        следующим шагом обновляет user_invite. accept_invite в этот момент
        ждёт блокировку user. Если бы он при этом уже держал блокировку
        user_invite (старый порядок), конкурент и accept ждали бы друг друга —
        deadlock. Проверяем и сам инвариант (строка приглашения свободна), и
        результат: ни одного deadlock, accept отклонён.
        """
        user, issued = await _staged_invite(
            session_factory, tenant_a, f"{competitor}-race@acme.io"
        )

        async with session_factory() as holder:
            locked = await UserRepository(holder, tenant_a.id).get_for_update(user.id)
            assert locked is not None

            async def _accept() -> str:
                async with session_factory() as session:
                    try:
                        await accept_invite(session, issued.token, PASSWORD)
                        return "ok"
                    except InviteInvalidError:
                        return "rejected"

            accept_task = asyncio.create_task(_accept())
            await _wait_until_blocked_on_lock(session_factory)

            # Пока accept ждёт user, строка приглашения НЕ должна быть им
            # заблокирована.
            async with session_factory() as probe:
                await probe.execute(
                    text("SELECT 1 FROM user_invite WHERE id = :id FOR UPDATE NOWAIT"),
                    {"id": issued.invite.id},
                )
                await probe.rollback()

            # Второй шаг конкурента — как в disable/resend: трогает приглашения.
            if competitor == "disable":
                await UserInviteRepository(holder, tenant_a.id).revoke_live_for_user(
                    user.id, datetime.now(timezone.utc)
                )
                locked.status = "disabled"
            else:
                await InviteService(holder, tenant_a.id).issue(locked, None)
            await holder.commit()

            assert await asyncio.wait_for(accept_task, timeout=10) == "rejected"

        # Принятие не прошло: пароль не задан.
        assert (await _get_user(session_factory, user.id)).password_hash is None

    async def test_concurrent_accept_disable_resend_never_error_out(
        self, session_factory, tenant_a
    ):
        """Нагрузочная проверка: accept, disable и resend одновременно по
        одному пользователю — допустимые исходы без единой ошибки БД."""
        for i in range(8):
            user, issued = await _staged_invite(
                session_factory, tenant_a, f"stress{i}@acme.io"
            )

            async def _accept() -> str:
                async with session_factory() as session:
                    try:
                        await accept_invite(session, issued.token, PASSWORD)
                        return "ok"
                    except InviteInvalidError:
                        return "rejected"

            async def _disable() -> str:
                async with session_factory() as session:
                    await ManagerService(session, tenant_a.id).disable(user.id)
                    return "disabled"

            async def _resend() -> str:
                async with session_factory() as session:
                    try:
                        await ManagerService(session, tenant_a.id).resend_invite(
                            user.id
                        )
                        return "resent"
                    except InvalidManagerStateError:
                        return "not-invited"

            results = await asyncio.gather(
                _accept(), _disable(), _resend(), return_exceptions=True
            )

            errors = [r for r in results if isinstance(r, BaseException)]
            assert not errors, f"итерация {i}: {errors!r}"
            assert not any(
                isinstance(r, DBAPIError) for r in results
            ), "deadlock/ошибка БД"
            # Приглашение не осталось живым при отключённом пользователе.
            final = await _get_user(session_factory, user.id)
            if final.status == "disabled":
                assert (
                    await _count(
                        session_factory,
                        UserInvite,
                        UserInvite.user_id == user.id,
                        UserInvite.used_at.is_(None),
                        UserInvite.revoked_at.is_(None),
                    )
                    == 0
                )
