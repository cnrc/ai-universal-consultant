"""Управление Managers организации: список, приглашения, профиль,
включение/отключение доступа, смена роли.

Сервис работает строго в рамках одной организации (customer_id) — все
обращения к пользователям идут через tenant-репозиторий, поэтому
пользователь другой организации недоступен: он «не найден».
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.capabilities import MANAGER_ROLE, ROLE_CAPABILITIES
from app.core.enums import TelegramLinkStatus, UserStatus
from app.models.phase2 import User
from app.repositories.user import UserInviteRepository, UserRepository
from app.schemas.manager import ManagerInviteRequest, ManagerUpdateRequest
from app.services.audit import (
    AuditAction,
    AuditEvent,
    record_audit_events,
)
from app.services.managers.exceptions import (
    EmailAlreadyRegisteredError,
    InvalidManagerStateError,
    ManagerNotFoundError,
    SelfActionForbiddenError,
)
from app.services.managers.invites import InviteService, IssuedInvite


def _telegram_link_status(user: User) -> TelegramLinkStatus:
    """Состояние привязки Telegram выводится из данных пользователя.

    telegram_user_id известен -> linked (username лишь контактная
    информация и на факт привязки не влияет); иначе pending, если указан
    username, и unlinked, если контакта нет.
    """
    if user.telegram_user_id is not None:
        return TelegramLinkStatus.LINKED
    if user.telegram_username:
        return TelegramLinkStatus.PENDING
    return TelegramLinkStatus.UNLINKED


class ManagerService:
    def __init__(
        self,
        session: AsyncSession,
        customer_id: UUID,
        actor: Optional[User] = None,
    ) -> None:
        self._session = session
        self._customer_id = customer_id
        self._actor = actor
        self._users = UserRepository(session, customer_id)
        self._invite_repo = UserInviteRepository(session, customer_id)
        self._invites = InviteService(session, customer_id)

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    async def list_all(self) -> list[User]:
        return await self._users.list_ordered()

    # ------------------------------------------------------------------
    # Создание / приглашение
    # ------------------------------------------------------------------

    async def stage_invited_manager(
        self, data: ManagerInviteRequest
    ) -> tuple[User, IssuedInvite, list[AuditEvent]]:
        """Создаёт Manager со статусом invited и выдаёт ему приглашение.

        НЕ делает commit: используется и отдельным приглашением, и
        созданием организации, где Manager должен зафиксироваться в одной
        транзакции с организацией. Возвращает события аудита, которые
        вызывающий код обязан записать после успешного commit.
        """
        if await self._users.email_exists(data.email):
            raise EmailAlreadyRegisteredError(
                "Пользователь с таким email уже существует"
            )

        try:
            user = await self._users.create(
                {
                    "email": data.email,
                    "full_name": data.full_name,
                    "role": MANAGER_ROLE,
                    "status": UserStatus.INVITED.value,
                    "password_hash": None,
                    "telegram_username": data.telegram_username,
                    "telegram_link_status": (
                        TelegramLinkStatus.PENDING.value
                        if data.telegram_username
                        else TelegramLinkStatus.UNLINKED.value
                    ),
                }
            )
        except IntegrityError as exc:
            # Гонка: email заняли между проверкой и вставкой.
            if "uq_user_email" in str(exc.orig):
                raise EmailAlreadyRegisteredError(
                    "Пользователь с таким email уже существует"
                ) from exc
            raise

        issued = await self._invites.issue(user, self._actor)
        events = [
            self._event(
                AuditAction.MANAGER_CREATED,
                user,
                {
                    "role": user.role,
                    "status": user.status,
                    "telegram_contact_provided": bool(user.telegram_username),
                },
            ),
            self._event(
                AuditAction.MANAGER_INVITE_ISSUED,
                user,
                {
                    "invite_id": str(issued.invite.id),
                    "expires_at": issued.expires_at.isoformat(),
                },
            ),
        ]
        return user, issued, events

    async def invite(self, data: ManagerInviteRequest) -> tuple[User, IssuedInvite]:
        """Приглашает дополнительного Manager в организацию."""
        try:
            user, issued, events = await self.stage_invited_manager(data)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        record_audit_events(events)
        return user, issued

    async def resend_invite(self, manager_id: UUID) -> tuple[User, IssuedInvite]:
        """Повторное приглашение: прежнее становится недействительным."""
        try:
            user = await self._get_for_update(manager_id)
            if user.status != UserStatus.INVITED:
                raise InvalidManagerStateError(
                    "Повторно пригласить можно только сотрудника, "
                    "который ещё не принял приглашение"
                )
            issued = await self._invites.issue(user, self._actor)
            event = self._event(
                AuditAction.MANAGER_INVITE_RESENT,
                user,
                {
                    "invite_id": str(issued.invite.id),
                    "expires_at": issued.expires_at.isoformat(),
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        record_audit_events([event])
        return user, issued

    # ------------------------------------------------------------------
    # Профиль, доступ, роль
    # ------------------------------------------------------------------

    async def update_profile(
        self, manager_id: UUID, data: ManagerUpdateRequest
    ) -> User:
        """Меняет имя и/или Telegram username.

        Email и роль здесь не меняются. Смена username не затрагивает уже
        подтверждённую привязку (telegram_user_id): привязка держится на
        неизменяемом Telegram ID, а не на username.
        """
        try:
            user = await self._get_for_update(manager_id)
            fields = data.model_fields_set
            changed: list[str] = []

            if (
                "full_name" in fields
                and data.full_name is not None
                and data.full_name != user.full_name
            ):
                user.full_name = data.full_name
                changed.append("full_name")

            if (
                "telegram_username" in fields
                and data.telegram_username != user.telegram_username
            ):
                user.telegram_username = data.telegram_username
                user.telegram_link_status = _telegram_link_status(user).value
                changed.append("telegram_username")

            event = None
            if changed:
                await self._flush_and_refresh(user)
                event = self._event(
                    AuditAction.MANAGER_PROFILE_UPDATED,
                    user,
                    {"changed_fields": changed},
                )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        if event:
            record_audit_events([event])
        return user

    async def disable(self, manager_id: UUID) -> User:
        """Отключает доступ: JWT больше не выдаётся и не принимается."""
        try:
            user = await self._get_for_update(manager_id)
            self._forbid_self(user, "Нельзя отключить собственную учётную запись")

            event = None
            if user.status != UserStatus.DISABLED:
                previous = user.status
                user.status = UserStatus.DISABLED.value
                # Ссылка-приглашение отключённого сотрудника не должна
                # оставаться рабочей.
                await self._invite_repo.revoke_live_for_user(
                    user.id, datetime.now(timezone.utc)
                )
                await self._flush_and_refresh(user)
                event = self._event(
                    AuditAction.MANAGER_DISABLED,
                    user,
                    {"previous_status": previous},
                )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        if event:
            record_audit_events([event])
        return user

    async def enable(self, manager_id: UUID) -> User:
        """Возвращает доступ отключённому сотруднику.

        Если он успел задать пароль — снова active. Если ни разу не
        принимал приглашение — возвращается в invited, и ему нужно
        выдать новое приглашение (старое при отключении отозвано).
        """
        try:
            user = await self._get_for_update(manager_id)

            event = None
            if user.status == UserStatus.DISABLED:
                user.status = (
                    UserStatus.ACTIVE.value
                    if user.password_hash
                    else UserStatus.INVITED.value
                )
                await self._flush_and_refresh(user)
                event = self._event(
                    AuditAction.MANAGER_ENABLED,
                    user,
                    {"restored_status": user.status},
                )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        if event:
            record_audit_events([event])
        return user

    async def change_role(self, manager_id: UUID, role: str) -> User:
        """Меняет роль. Право на это (roles.manage) проверяет роутер."""
        if role not in ROLE_CAPABILITIES:
            raise InvalidManagerStateError("Неизвестная роль")

        try:
            user = await self._get_for_update(manager_id)
            self._forbid_self(user, "Нельзя изменить собственную роль")

            event = None
            if user.role != role:
                previous = user.role
                user.role = role
                await self._flush_and_refresh(user)
                event = self._event(
                    AuditAction.MANAGER_ROLE_CHANGED,
                    user,
                    {"from_role": previous, "to_role": role},
                )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        if event:
            record_audit_events([event])
        return user

    # ------------------------------------------------------------------
    # Внутреннее
    # ------------------------------------------------------------------

    async def _get_for_update(self, manager_id: UUID) -> User:
        user = await self._users.get_for_update(manager_id)
        if user is None:
            raise ManagerNotFoundError("Manager не найден")
        return user

    def _forbid_self(self, user: User, message: str) -> None:
        if self._actor is not None and user.id == self._actor.id:
            raise SelfActionForbiddenError(message)

    async def _flush_and_refresh(self, user: User) -> None:
        # refresh нужен, чтобы серверные значения (updated_at) были
        # загружены сейчас: ленивая подгрузка в async-сессии недопустима.
        await self._session.flush()
        await self._session.refresh(user)

    def _event(
        self, action: AuditAction, user: User, payload: dict[str, object]
    ) -> AuditEvent:
        return AuditEvent(
            action=action,
            customer_id=self._customer_id,
            actor_user_id=self._actor.id if self._actor else None,
            entity_type="user",
            entity_id=user.id,
            payload=dict(payload),
        )
