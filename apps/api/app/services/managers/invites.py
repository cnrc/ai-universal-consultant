"""Выдача и принятие одноразовых приглашений Manager."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import UserStatus
from app.core.security import (
    generate_invite_token,
    hash_invite_token,
    hash_password,
)
from app.models.phase2 import User, UserInvite
from app.repositories.user import (
    UserInviteRepository,
    UserRepository,
    find_invite_for_update,
    find_invite_owner,
)
from app.services.audit import AuditAction, AuditEvent, record_audit_event
from app.services.managers.exceptions import InviteInvalidError, WeakPasswordError


def build_invite_url(token: str) -> str:
    """Ссылка на страницу принятия приглашения.

    Токен передаётся во фрагменте (#), а не в query/path: фрагмент не
    отправляется на сервер, поэтому не попадает в access-логи, прокси и
    заголовок Referer.
    """
    base = settings.BASE_URL.rstrip("/")
    return f"{base}/accept-invite#token={token}"


@dataclass(frozen=True)
class IssuedInvite:
    """Только что выданное приглашение вместе с открытым токеном.

    Токен живёт лишь в памяти на время обработки запроса; в БД лежит
    только хэш (invite.token_hash).
    """

    invite: UserInvite
    token: str

    @property
    def url(self) -> str:
        return build_invite_url(self.token)

    @property
    def expires_at(self) -> datetime:
        return self.invite.expires_at


class InviteService:
    """Выдача приглашений внутри одной организации (без commit)."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._invites = UserInviteRepository(session, customer_id)

    async def issue(self, user: User, created_by: Optional[User]) -> IssuedInvite:
        """Выдаёт новое приглашение, отзывая прежние живые.

        Транзакцией управляет вызывающий код: приглашение должно
        фиксироваться вместе с изменением пользователя.
        """
        now = datetime.now(timezone.utc)
        await self._invites.revoke_live_for_user(user.id, now)

        token = generate_invite_token()
        invite = await self._invites.create(
            {
                "user_id": user.id,
                "token_hash": hash_invite_token(token),
                "expires_at": now + timedelta(hours=settings.INVITE_TOKEN_TTL_HOURS),
                "created_by_user_id": created_by.id if created_by else None,
            }
        )
        return IssuedInvite(invite=invite, token=token)


async def accept_invite(session: AsyncSession, token: str, password: str) -> User:
    """Принимает приглашение: задаёт пароль и активирует пользователя.

    Всё в одной транзакции под блокировкой, поэтому одноразовость держится
    и при параллельных запросах с одним токеном. Любая причина отказа даёт
    один и тот же InviteInvalidError.

    Порядок блокировок: user, затем user_invite — такой же, как у
    resend_invite и disable. Иначе принятие (invite -> user) и отзыв
    (user -> invite) приглашения при гонке взаимно блокируют друг друга
    (deadlock PostgreSQL, HTTP 500). Поэтому строка приглашения сначала
    читается без блокировки только ради идентификаторов, а состояние
    приглашения проверяется заново уже под блокировкой.
    """
    now = datetime.now(timezone.utc)
    token_hash = hash_invite_token(token)

    owner = await find_invite_owner(session, token_hash)
    if owner is None:
        await session.rollback()
        raise InviteInvalidError("Приглашение недействительно или истекло")
    customer_id, user_id = owner

    users = UserRepository(session, customer_id)
    user = await users.get_for_update(user_id)
    invite = await find_invite_for_update(session, token_hash)
    if (
        user is None
        or user.status != UserStatus.INVITED
        or invite is None
        or invite.user_id != user.id
        or invite.used_at is not None
        or invite.revoked_at is not None
        or invite.expires_at <= now
    ):
        await session.rollback()
        raise InviteInvalidError("Приглашение недействительно или истекло")

    if password.strip().lower() == user.email.lower():
        await session.rollback()
        raise WeakPasswordError("Пароль не должен совпадать с email")

    user.password_hash = hash_password(password)
    user.status = UserStatus.ACTIVE.value
    invite.used_at = now
    await session.flush()
    await session.refresh(user)

    event = AuditEvent(
        action=AuditAction.MANAGER_INVITE_ACCEPTED,
        customer_id=user.customer_id,
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        payload={"invite_id": str(invite.id)},
    )
    await session.commit()
    record_audit_event(event)
    return user
