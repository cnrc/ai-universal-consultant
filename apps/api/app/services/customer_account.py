from typing import Optional, List
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.customer_account import CustomerAccountRepository
from app.schemas.customer_account import (
    CustomerAccountCreate,
    CustomerAccountUpdate,
)
from app.models.phase2 import CustomerAccount


class CustomerAccountService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = CustomerAccountRepository(session)
        self._session = session

    async def create(self, data: CustomerAccountCreate) -> CustomerAccount:
        instance = await self._repo.create(data.model_dump())
        await self._session.commit()
        return instance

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
        
        # Проверяем, существует ли уже такой URL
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
        
        Args:
            customer_id: ID организации
            url: URL для удаления
            
        Returns:
            bool: True если URL удален, False если не найден
            
        Raises:
            ValueError: Если организация не найдена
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