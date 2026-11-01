from typing import Optional, List
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.customer_account import CustomerAccountRepository
from app.schemas.customer_account import (
    CustomerAccountCreate,
    CustomerAccountCreateWithManager,
    CustomerAccountUpdate,
)
from app.models.phase2 import CustomerAccount, User
from app.services.audit import AuditAction, AuditEvent, record_audit_events
from app.services.managers import IssuedInvite, ManagerService


class OrganizationNameTakenError(Exception):
    """Организация с таким названием уже существует."""


class CustomerAccountService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = CustomerAccountRepository(session)
        self._session = session

    async def create(self, data: CustomerAccountCreate) -> CustomerAccount:
        instance = await self._repo.create(data.model_dump())
        await self._session.commit()
        return instance

    async def create_with_first_manager(
        self,
        data: CustomerAccountCreateWithManager,
        actor: Optional[User] = None,
    ) -> tuple[CustomerAccount, User, IssuedInvite]:
        """Создаёт организацию и её первого Manager в ОДНОЙ транзакции.

        Организация, Manager и его приглашение фиксируются одним commit.
        Любая ошибка (занятое название или email, сбой БД) откатывает всё:
        частично настроенной организации не остаётся.
        """
        try:
            account = await self._repo.create(
                data.model_dump(exclude={"first_manager"})
            )
            manager, issued, manager_events = await ManagerService(
                self._session, account.id, actor
            ).stage_invited_manager(data.first_manager)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            if "uq_customer_account_name" in str(exc.orig):
                raise OrganizationNameTakenError(
                    "Организация с таким названием уже существует"
                ) from exc
            raise
        except Exception:
            await self._session.rollback()
            raise

        record_audit_events(
            [
                AuditEvent(
                    action=AuditAction.ORGANIZATION_CREATED,
                    customer_id=account.id,
                    actor_user_id=actor.id if actor else None,
                    entity_type="customer_account",
                    entity_id=account.id,
                    payload={"status": account.status},
                ),
                *manager_events,
            ]
        )
        return account, manager, issued

    async def get(self, id: UUID) -> Optional[CustomerAccount]:
        return await self._repo.get(id)

    async def list(self) -> list[CustomerAccount]:
        return await self._repo.list()

    async def update(
        self, id: UUID, data: CustomerAccountUpdate
    ) -> Optional[CustomerAccount]:
        dump = data.model_dump(exclude_unset=True)
        if not dump:
            return await self._repo.get(id)
        instance = await self._repo.update(id, dump)
        if instance:
            await self._session.commit()
        return instance

    async def delete(self, id: UUID) -> bool:
        result = await self._repo.delete(id)
        if result:
            await self._session.commit()
        return result

    async def get_allowed_import_urls(self, customer_id: UUID) -> List[str]:
        """
        Получить список разрешенных URL для импорта.
        """
        account = await self._repo.get(customer_id)
        if account is None:
            return []
        return account.allowed_import_urls or []

    async def add_allowed_import_url(self, customer_id: UUID, url: str) -> bool:
        """
        Добавить URL в список разрешенных.
        """
        account = await self._repo.get(customer_id)
        if account is None:
            raise ValueError(f"Customer account {customer_id} not found")

        current_urls = account.allowed_import_urls or []

        if url in current_urls:
            return False

        updated_urls = current_urls + [url]
        account.allowed_import_urls = updated_urls

        await self._session.commit()
        await self._session.refresh(account)
        return True

    async def delete_allowed_import_url(self, customer_id: UUID, url: str) -> bool:
        """
        Удалить URL из списка разрешенных.
        """
        account = await self._repo.get(customer_id)
        if account is None:
            raise ValueError(f"Customer account {customer_id} not found")

        current_urls = account.allowed_import_urls or []

        # Проверяем, существует ли URL
        if url not in current_urls:
            return False

        # Удаляем URL
        updated_urls = [u for u in current_urls if u != url]
        account.allowed_import_urls = updated_urls

        await self._session.commit()
        await self._session.refresh(account)
        return True
