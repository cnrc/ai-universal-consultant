from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.phase2 import LlmProviderConfig
from app.repositories.tenant import BaseTenantRepository


class LlmProviderConfigRepository(BaseTenantRepository[LlmProviderConfig]):
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        super().__init__(session, customer_id, LlmProviderConfig)
