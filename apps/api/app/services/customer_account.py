from typing import Optional, List
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.repositories.customer_account import CustomerAccountRepository
from app.repositories.telegram import list_bot_configs_for_customer
from app.schemas.customer_account import (
    CustomerAccountCreate,
    CustomerAccountCreateWithManager,
    CustomerAccountUpdate,
)
from app.models.phase2 import CustomerAccount, User
from app.services.audit import AuditAction, AuditEvent, record_audit_events
from app.services.managers import IssuedInvite, ManagerService
from app.services.telegram_connection import (
    TelegramWebhookRemovalError,
    config_known_bot_ids,
)
from app.services.telegram_lifecycle import (
    cleanup_single_config_webhook,
    collect_webhook_restore_targets,
    restore_webhooks_after_failed_delete,
)
from app.services.telegram_locks import acquire_telegram_locks, collect_lock_names

logger = get_logger(__name__)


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
        # При удалении организации каскад БД удалил бы telegram_bot_config,
        # не сняв webhook в Telegram. Снимаем подтверждённо под locks; при
        # временной ошибке удаление не выполняем, credentials остаются для
        # повтора.
        for _ in range(4):
            await self._session.rollback()
            pre_configs = await list_bot_configs_for_customer(self._session, id)
            pre_signature = [
                (cfg.id, tuple(config_known_bot_ids(cfg))) for cfg in pre_configs
            ]
            bot_ids: list[int | None] = []
            for cfg in pre_configs:
                bot_ids.extend(config_known_bot_ids(cfg))
            lock_names = collect_lock_names(
                customer_id=id,
                bot_ids=bot_ids,
            )
            for cfg in pre_configs:
                lock_names.append(f"agent:{cfg.agent_id}")
            restart = False
            await self._session.rollback()
            async with acquire_telegram_locks(
                self._session,
                *lock_names,
                timeout_error=lambda: TelegramWebhookRemovalError(
                    503,
                    "lock_timeout",
                    "Другая операция с подключением ещё выполняется. "
                    "Повторите попытку.",
                ),
            ):
                await self._session.rollback()
                configs = await list_bot_configs_for_customer(self._session, id)
                signature = [
                    (cfg.id, tuple(config_known_bot_ids(cfg))) for cfg in configs
                ]
                if signature != pre_signature:
                    restart = True
                else:
                    restore_targets = collect_webhook_restore_targets(configs)
                    try:
                        for cfg in configs:
                            await cleanup_single_config_webhook(self._session, cfg)
                    except TelegramWebhookRemovalError:
                        # Промежуточные cleanup коммитят снятие webhook по
                        # одному боту. Если на следующем боте Telegram упал,
                        # организация остаётся существовать — возвращаем уже
                        # снятые webhook'и, чтобы не оставить её молча частично
                        # отключённой. При невозможности восстановить конкретный
                        # webhook helper фиксирует явное состояние ошибки.
                        await self._session.rollback()
                        if restore_targets:
                            await restore_webhooks_after_failed_delete(
                                self._session,
                                restore_targets,
                                reason="Удаление организации не выполнено: "
                                "webhook восстановлен после ошибки.",
                            )
                        raise
                    result = await self._repo.delete(id)
                    if result:
                        try:
                            await self._session.commit()
                        except Exception as exc:  # noqa: BLE001
                            await self._session.rollback()
                            logger.error(
                                "customer_account_delete_commit_failed",
                                customer_id=str(id),
                                error_type=type(exc).__name__,
                            )
                            if restore_targets:
                                await restore_webhooks_after_failed_delete(
                                    self._session, restore_targets
                                )
                            raise TelegramWebhookRemovalError(
                                503,
                                "storage_error",
                                "Не удалось удалить организацию. Повторите попытку.",
                            ) from None
                    return result
            if not restart:
                break
        raise TelegramWebhookRemovalError(
            409,
            "connection_changed",
            "Состояние подключения изменилось во время удаления. Повторите попытку.",
        )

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
