from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.telegram import TelegramBotConfig, TelegramWebhookRemoval
from app.repositories.tenant import BaseTenantRepository


class TelegramBotConfigRepository(BaseTenantRepository[TelegramBotConfig]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, TelegramBotConfig)

    async def get_by_bot_id(self, bot_id: UUID) -> Optional[TelegramBotConfig]:
        """
        Глобальный поиск без tenant-фильтра.

        webhook приходит без tenant-контекста,
        tenant определяется из найденного bot_config.
        """
        stmt = select(TelegramBotConfig).where(TelegramBotConfig.id == bot_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_agent_id(self, agent_id: UUID) -> Optional[TelegramBotConfig]:
        stmt = self._apply_tenant_filter(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()  # type: ignore[no-any-return]

    async def get_by_telegram_bot_id(
        self, telegram_bot_id: int
    ) -> Optional[TelegramBotConfig]:
        """Глобальный поиск по Telegram id бота (без tenant-фильтра).

        Нужен только для проверки «бот уже занят»: один бот = один webhook
        на всю платформу.
        """
        stmt = select(TelegramBotConfig).where(
            TelegramBotConfig.bot_telegram_id == telegram_bot_id
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_telegram_bot_id_including_pending(
        self, telegram_bot_id: int
    ) -> list[TelegramBotConfig]:
        stmt = select(TelegramBotConfig).where(
            or_(
                TelegramBotConfig.bot_telegram_id == telegram_bot_id,
                TelegramBotConfig.pending_bot_telegram_id == telegram_bot_id,
            )
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


async def get_bot_config_global(
    session: AsyncSession, config_id: UUID
) -> Optional[TelegramBotConfig]:
    result = await session.execute(
        select(TelegramBotConfig).where(TelegramBotConfig.id == config_id)
    )
    return result.scalar_one_or_none()


async def get_bot_config_by_agent_global(
    session: AsyncSession, agent_id: UUID
) -> Optional[TelegramBotConfig]:
    result = await session.execute(
        select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
    )
    return result.scalar_one_or_none()


async def list_bot_configs_for_customer(
    session: AsyncSession, customer_id: UUID
) -> list[TelegramBotConfig]:
    result = await session.execute(
        select(TelegramBotConfig)
        .where(TelegramBotConfig.customer_id == customer_id)
        .order_by(TelegramBotConfig.created_at, TelegramBotConfig.id)
    )
    return list(result.scalars().all())


async def list_bot_configs_by_agent_ids_global(
    session: AsyncSession, agent_ids: list[UUID]
) -> list[TelegramBotConfig]:
    if not agent_ids:
        return []
    result = await session.execute(
        select(TelegramBotConfig)
        .where(TelegramBotConfig.agent_id.in_(agent_ids))
        .order_by(TelegramBotConfig.created_at, TelegramBotConfig.id)
    )
    return list(result.scalars().all())


async def list_legacy_bot_configs_global(
    session: AsyncSession,
) -> list[TelegramBotConfig]:
    result = await session.execute(
        select(TelegramBotConfig)
        .where(TelegramBotConfig.bot_telegram_id.is_(None))
        .order_by(TelegramBotConfig.created_at, TelegramBotConfig.id)
    )
    return list(result.scalars().all())


async def list_unresolved_legacy_bot_configs_global(
    session: AsyncSession,
) -> list[TelegramBotConfig]:
    """Строки с неразрешённым активным Telegram id.

    Pending-поля намеренно не фильтруются: legacy-бот A, для которого уже
    начата замена на B (pending_bot_telegram_id = B), остаётся активным, пока
    замена не подтверждена. Его идентичность по-прежнему определяется из
    активного токена и должна учитываться глобальной уникальностью.
    """
    result = await session.execute(
        select(TelegramBotConfig)
        .where(TelegramBotConfig.bot_telegram_id.is_(None))
        .order_by(TelegramBotConfig.created_at, TelegramBotConfig.id)
    )
    return list(result.scalars().all())


async def list_configs_using_bot_id(
    session: AsyncSession,
    bot_telegram_id: int,
    *,
    include_legacy: bool = False,
) -> list[TelegramBotConfig]:
    """Конфигурации, занимающие реального бота.

    Legacy-строки (webhook_status = 'legacy_unverified') игнорируются до
    переподключения через админку и не блокируют подключение того же бота
    другим агентом. ``include_legacy=True`` используется только recovery для
    обнаружения конфликтов старых записей.
    """
    active_condition = TelegramBotConfig.bot_telegram_id == bot_telegram_id
    if not include_legacy:
        active_condition = and_(
            active_condition,
            TelegramBotConfig.webhook_status != "legacy_unverified",
        )
    result = await session.execute(
        select(TelegramBotConfig).where(
            or_(
                active_condition,
                TelegramBotConfig.pending_bot_telegram_id == bot_telegram_id,
            )
        )
    )
    return list(result.scalars().all())


class TelegramWebhookRemovalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        customer_id: UUID,
        bot_telegram_id: Optional[int],
        bot_token_encrypted: bytes,
        reason: str,
        source_config_id: Optional[UUID] = None,
        last_error: Optional[str] = None,
        next_attempt_at: Optional[datetime] = None,
    ) -> TelegramWebhookRemoval:
        job = TelegramWebhookRemoval(
            customer_id=customer_id,
            source_config_id=source_config_id,
            bot_telegram_id=bot_telegram_id,
            bot_token_encrypted=bot_token_encrypted,
            reason=reason,
            attempts=1,
            last_error=last_error,
            next_attempt_at=next_attempt_at,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def get(self, job_id: UUID) -> Optional[TelegramWebhookRemoval]:
        result = await self._session.execute(
            select(TelegramWebhookRemoval).where(TelegramWebhookRemoval.id == job_id)
        )
        return result.scalar_one_or_none()

    async def list_pending(
        self,
        *,
        bot_telegram_id: Optional[int] = None,
        limit: int = 50,
        now: Optional[datetime] = None,
    ) -> list[TelegramWebhookRemoval]:
        """Задания, готовые к попытке сейчас.

        Порядок: сначала давно не пытавшиеся (next_attempt_at NULL или
        наименьший), затем по числу попыток и времени создания. Задания с
        будущим next_attempt_at не занимают лимит выборки, поэтому
        неисправимые записи не блокируют остальную очередь.
        """
        current_time = now or datetime.now(timezone.utc)
        stmt = (
            select(TelegramWebhookRemoval)
            .where(
                or_(
                    TelegramWebhookRemoval.next_attempt_at.is_(None),
                    TelegramWebhookRemoval.next_attempt_at <= current_time,
                )
            )
            .order_by(
                TelegramWebhookRemoval.next_attempt_at.asc().nullsfirst(),
                TelegramWebhookRemoval.attempts.asc(),
                TelegramWebhookRemoval.created_at.asc(),
                TelegramWebhookRemoval.id.asc(),
            )
        )
        if bot_telegram_id is not None:
            stmt = stmt.where(TelegramWebhookRemoval.bot_telegram_id == bot_telegram_id)
        stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def has_pending(self, bot_telegram_id: int) -> bool:
        result = await self._session.execute(
            select(TelegramWebhookRemoval.id)
            .where(TelegramWebhookRemoval.bot_telegram_id == bot_telegram_id)
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def has_pending_for_config(self, source_config_id: UUID) -> bool:
        result = await self._session.execute(
            select(TelegramWebhookRemoval.id)
            .where(TelegramWebhookRemoval.source_config_id == source_config_id)
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def delete(self, job: TelegramWebhookRemoval) -> None:
        await self._session.delete(job)
