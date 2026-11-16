from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.telegram import TelegramBotConfig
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
