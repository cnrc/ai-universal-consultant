"""Быстрые unit-тесты жизненного цикла Manager (без БД)."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import status
from pydantic import ValidationError

from app.core.enums import UserStatus
from app.core.security import (
    create_access_token,
    generate_invite_token,
    hash_invite_token,
    hash_password,
)
from app.models.phase2 import User
from app.schemas.manager import (
    AcceptInviteRequest,
    ManagerInviteRequest,
    ManagerUpdateRequest,
    normalize_telegram_username,
)
from app.services.audit import AuditAction, AuditEvent
from app.services.managers.invites import build_invite_url

pytestmark = pytest.mark.unit


class TestInviteToken:
    def test_token_is_random_and_hash_is_stable_sha256(self):
        first, second = generate_invite_token(), generate_invite_token()
        assert first != second
        assert len(first) >= 40
        digest = hash_invite_token(first)
        assert digest == hash_invite_token(first)
        assert len(digest) == 64 and digest != first

    def test_invite_url_keeps_token_in_fragment(self):
        url = build_invite_url("tok123")
        assert url.endswith("/accept-invite#token=tok123")
        assert "?" not in url


class TestUserCanAuthenticate:
    @pytest.mark.parametrize(
        ("user_status", "allowed"),
        [
            (UserStatus.ACTIVE.value, True),
            (None, True),  # несохранённый объект (в БД колонка NOT NULL)
            (UserStatus.DISABLED.value, False),
            (UserStatus.INVITED.value, False),
            ("something-unknown", False),  # fail-closed
        ],
    )
    def test_matrix(self, user_status, allowed):
        user = User(email="a@acme.io", role="manager", status=user_status)
        assert user.can_authenticate is allowed


class TestSchemas:
    def test_email_and_name_are_normalized(self):
        data = ManagerInviteRequest(
            full_name="  Иван  ", email=" Ivan@Acme.IO ", telegram_username="@ivan_p1"
        )
        assert (data.full_name, data.email, data.telegram_username) == (
            "Иван",
            "ivan@acme.io",
            "ivan_p1",
        )

    @pytest.mark.parametrize("value", ["", "  ", "@"])
    def test_blank_telegram_username_means_no_contact(self, value):
        assert normalize_telegram_username(value) is None

    @pytest.mark.parametrize("value", ["abcd", "1abcde", "with space", "a" * 33])
    def test_invalid_telegram_username(self, value):
        with pytest.raises(ValueError):
            normalize_telegram_username(value)

    def test_update_forbids_extra_and_null_name(self):
        with pytest.raises(ValidationError):
            ManagerUpdateRequest.model_validate({"email": "x@acme.io"})
        with pytest.raises(ValidationError):
            ManagerUpdateRequest.model_validate({"full_name": None})
        assert ManagerUpdateRequest.model_validate(
            {"telegram_username": None}
        ).model_fields_set == {"telegram_username"}

    @pytest.mark.parametrize("password", ["short", " " * 12])
    def test_weak_password_rejected(self, password):
        with pytest.raises(ValidationError):
            AcceptInviteRequest(token="t" * 20, password=password)


class TestAuditEvent:
    @pytest.mark.parametrize(
        "key",
        [
            "token",
            "invite_url",
            "password_hash",
            "email",
            "full_name",
            "telegram_username",
        ],
    )
    def test_secrets_and_pii_keys_are_refused(self, key):
        with pytest.raises(ValueError):
            AuditEvent(
                action=AuditAction.MANAGER_CREATED,
                customer_id=uuid4(),
                actor_user_id=None,
                entity_type="user",
                entity_id=uuid4(),
                payload={key: "x"},
            )

    def test_safe_payload_is_accepted(self):
        event = AuditEvent(
            action=AuditAction.MANAGER_ROLE_CHANGED,
            customer_id=uuid4(),
            actor_user_id=uuid4(),
            entity_type="user",
            entity_id=uuid4(),
            payload={"from_role": "manager", "to_role": "admin"},
        )
        assert event.payload["to_role"] == "admin"


class TestDisabledUserIsBlockedWithoutDb:
    """get_current_user и login с замоканной БД (как в tests/integrations/test_auth)."""

    def _user(self, status_value: str) -> User:
        return User(
            id=uuid4(),
            customer_id=uuid4(),
            email="dis@acme.io",
            password_hash=hash_password("correct-horse-battery"),
            role="manager",
            status=status_value,
        )

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_disabled_user_jwt_is_rejected(self, mock_execute, client):
        user = self._user("disabled")
        mock_execute.return_value = MagicMock(
            scalars=lambda: MagicMock(first=lambda: user)
        )
        token = create_access_token(
            data={"sub": str(user.id), "customer_id": str(user.customer_id)}
        )
        response = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_disabled_user_gets_no_jwt_on_login(self, mock_execute, client):
        user = self._user("disabled")
        mock_execute.return_value = MagicMock(
            scalars=lambda: MagicMock(first=lambda: user)
        )
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "dis@acme.io", "password": "correct-horse-battery"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "access_token" not in response.text

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_invited_user_without_password_cannot_login(self, mock_execute, client):
        user = self._user("invited")
        user.password_hash = None
        mock_execute.return_value = MagicMock(
            scalars=lambda: MagicMock(first=lambda: user)
        )
        response = client.post(
            "/api/v1/auth/login", data={"username": "dis@acme.io", "password": "x" * 12}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
