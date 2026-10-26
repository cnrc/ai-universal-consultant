"""Репозитории сотрудников организации и их приглашений."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.capabilities import MANAGER_ROLE
from app.models.phase2 import User, UserInvite
from app.repositories.tenant import BaseTenantRepository


class UserRepository(BaseTenantRepository[User]):
    """Managers ОДНОЙ организации: все чтения и записи ограничены
    customer_id (BaseTenantRepository), так что пользователь другого
    tenant для этого репозитория просто не существует.

    Дополнительно ограничены ролью: репозиторий видит только Managers
    (role == "manager"). Платформенный admin принадлежит организации
    платформы и имеет доступ ко всем tenant — им нельзя управлять через
    жизненный цикл Managers (отключение, повторное приглашение и т.д.),
    поэтому для этого репозитория он, как и чужой tenant, «не найден».
    """

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, User)

    async def list_ordered(self) -> list[User]:
        stmt = (
            self._apply_tenant_filter(select(User))
            .where(User.role == MANAGER_ROLE)
            .order_by(User.created_at, User.id)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_for_update(self, id: UUID) -> Optional[User]:
        """Строка Manager своего tenant с блокировкой на время транзакции —
        чтобы смена статуса/роли и принятие приглашения не гонялись друг
        с другом.

        ПОРЯДОК БЛОКИРОВОК во всём модуле: сначала строка user, потом
        строки user_invite (см. accept_invite, resend_invite, disable).
        Единый порядок исключает deadlock между конкурирующими запросами.

        populate_existing: результат — свежее состояние строки под
        блокировкой, а не устаревший объект из identity map сессии.
        """
        stmt = (
            self._apply_tenant_filter(select(User))
            .where(User.id == id, User.role == MANAGER_ROLE)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def email_exists(self, email: str) -> bool:
        """Занят ли email — среди ВСЕХ организаций и без учёта регистра.

        Намеренно не ограничен tenant: email — логин, глобально уникальный
        (uq_user_email_lower), поэтому дубль в чужой организации тоже конфликт.
        """
        stmt = select(User.id).where(func.lower(User.email) == email.lower()).limit(1)
        result = await self._session.execute(stmt)
        return result.first() is not None


class UserInviteRepository(BaseTenantRepository[UserInvite]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, UserInvite)

    async def revoke_live_for_user(self, user_id: UUID, now: datetime) -> int:
        """Отзывает все живые (не использованные и не отозванные)
        приглашения пользователя. Возвращает число отозванных."""
        stmt = self._apply_tenant_filter(
            update(UserInvite).where(
                UserInvite.user_id == user_id,
                UserInvite.used_at.is_(None),
                UserInvite.revoked_at.is_(None),
            )
        ).values(revoked_at=now)
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)


async def find_invite_owner(
    session: AsyncSession, token_hash: str
) -> Optional[tuple[UUID, UUID]]:
    """(customer_id, user_id) владельца приглашения по хэшу токена — БЕЗ
    блокировки.

    Нужен, чтобы при принятии приглашения сначала заблокировать строку
    user и только потом строку user_invite (общий порядок блокировок, см.
    UserRepository.get_for_update). Возвращает только идентификаторы, а не
    ORM-объект: состояние приглашения читается заново под блокировкой.

    Это, как и find_invite_for_update, осознанно НЕ tenant-ограниченное
    чтение: при принятии приглашения пользователь ещё не аутентифицирован,
    и организацию определяет сам токен (его хэш — секрет-идентификатор).
    Дальнейшая работа идёт через репозитории, привязанные к customer_id.
    """
    stmt = select(UserInvite.customer_id, UserInvite.user_id).where(
        UserInvite.token_hash == token_hash
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        return None
    return row.customer_id, row.user_id


async def find_invite_for_update(
    session: AsyncSession, token_hash: str
) -> Optional[UserInvite]:
    """Находит приглашение по хэшу токена и блокирует строку.

    Вызывать только ПОСЛЕ блокировки строки user этого приглашения
    (порядок блокировок user -> user_invite). populate_existing
    гарантирует, что used_at/revoked_at прочитаны заново под блокировкой.
    """
    stmt = (
        select(UserInvite)
        .where(UserInvite.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()
