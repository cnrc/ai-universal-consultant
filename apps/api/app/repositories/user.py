"""Репозитории сотрудников организации и их приглашений."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.phase2 import User, UserInvite
from app.repositories.tenant import BaseTenantRepository


class UserRepository(BaseTenantRepository[User]):
    """Сотрудники ОДНОЙ организации: все чтения и записи ограничены
    customer_id (BaseTenantRepository), так что пользователь другого
    tenant для этого репозитория просто не существует."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, User)

    async def list_ordered(self) -> list[User]:
        stmt = self._apply_tenant_filter(select(User)).order_by(
            User.created_at, User.id
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_for_update(self, id: UUID) -> Optional[User]:
        """Строка пользователя своего tenant с блокировкой на время
        транзакции — чтобы смена статуса/роли и принятие приглашения не
        гонялись друг с другом."""
        stmt = self._apply_tenant_filter(
            select(User).where(User.id == id).with_for_update()
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def email_exists(self, email: str) -> bool:
        """Занят ли email — среди ВСЕХ организаций и без учёта регистра.

        Намеренно не ограничен tenant: email — логин, глобально уникальный
        (uq_user_email), поэтому дубль в чужой организации тоже конфликт.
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


async def find_invite_for_update(
    session: AsyncSession, token_hash: str
) -> Optional[UserInvite]:
    """Находит приглашение по хэшу токена и блокирует строку.

    Единственное осознанно НЕ tenant-ограниченное чтение в этом модуле:
    при принятии приглашения пользователь ещё не аутентифицирован, и
    организацию определяет сам токен (его хэш — секрет-идентификатор).
    Дальнейшая работа идёт через репозитории, привязанные к
    invite.customer_id.
    """
    stmt = (
        select(UserInvite).where(UserInvite.token_hash == token_hash).with_for_update()
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()
