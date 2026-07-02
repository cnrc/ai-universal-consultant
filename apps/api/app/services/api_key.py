from uuid import UUID
from typing import Sequence
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
import secrets

from app.models.phase2 import ApiKey, ApiKeyDomain, Agent
from app.core.security import generate_widget_api_key, hash_widget_api_key
from app.api.dependencies import _extract_domain_from_url


class ApiKeyService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_key(self, agent_id: UUID, name: str, customer_id: UUID) -> dict:
        """Выпустить новый API key. Сохраняет только хэш."""
        agent_query = select(Agent).where(
            Agent.id == agent_id, Agent.customer_id == customer_id
        )
        result = await self.db.execute(agent_query)
        agent = result.scalar_one_or_none()

        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Agent not found in the scope of current customer.",
            )
        raw_key = generate_widget_api_key()
        key_hash = hash_widget_api_key(raw_key)
        public_id = secrets.token_hex(8)

        db_key = ApiKey(
            customer_id=customer_id,
            agent_id=agent_id,
            public_id=public_id,
            key_hash=key_hash,
            name=name,
        )
        self.db.add(db_key)
        await self.db.commit()
        await self.db.refresh(db_key)

        full_api_key = f"wgt_live_{public_id}_{raw_key}"

        return {
            "id": db_key.id,
            "customer_id": db_key.customer_id,
            "public_id": db_key.public_id,
            "agent_id": db_key.agent_id,
            "name": db_key.name,
            "api_key": full_api_key,
        }

    async def rotate_key(self, api_key_id: UUID, customer_id: UUID) -> dict:
        """Ротация API-ключа. Генерирует новый хэш для существующего ID."""
        stmt = select(ApiKey).where(
            ApiKey.id == api_key_id, ApiKey.customer_id == customer_id
        )
        result = await self.db.execute(stmt)
        db_key = result.scalar_one_or_none()

        if not db_key:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Ключ не найден"
            )

        raw_key = generate_widget_api_key()
        db_key.key_hash = hash_widget_api_key(raw_key)
        public_id = secrets.token_hex(8)
        db_key.public_id = public_id

        full_api_key = f"wgt_live_{public_id}_{raw_key}"

        await self.db.commit()
        await self.db.refresh(db_key)

        return {
            "id": db_key.id,
            "customer_id": db_key.customer_id,
            "public_id": db_key.public_id,
            "agent_id": db_key.agent_id,
            "name": db_key.name,
            "api_key": full_api_key,
        }

    async def list_keys(self, customer_id: UUID) -> Sequence[ApiKey]:
        """Получить метаданные всех ключей тенанта."""
        stmt = select(ApiKey).where(ApiKey.customer_id == customer_id)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def delete_key(self, api_key_id: UUID, customer_id: UUID) -> None:
        """Удалить API-ключ. Каскадно удаляет привязанные домены."""
        stmt = delete(ApiKey).where(
            ApiKey.id == api_key_id, ApiKey.customer_id == customer_id
        )
        result = await self.db.execute(stmt)
        if result.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Ключ не найден"
            )
        await self.db.commit()

    async def add_domain(
        self, api_key_id: UUID, domain_name: str, customer_id: UUID
    ) -> ApiKeyDomain:
        """Добавить домен в белый список с предварительной нормализацией."""
        stmt_key = select(ApiKey).where(
            ApiKey.id == api_key_id, ApiKey.customer_id == customer_id
        )
        result_key = await self.db.execute(stmt_key)
        if not result_key.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="API-ключ не найден"
            )

        normalized_domain = _extract_domain_from_url(domain_name)
        if not normalized_domain:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Некорректный формат имени домена",
            )

        db_domain = ApiKeyDomain(
            customer_id=customer_id,
            api_key_id=api_key_id,
            domain_name=normalized_domain,
        )
        self.db.add(db_domain)
        await self.db.commit()
        await self.db.refresh(db_domain)
        return db_domain

    async def list_domains(
        self, api_key_id: UUID, customer_id: UUID
    ) -> Sequence[ApiKeyDomain]:
        """Получить все домены для конкретного ключа."""
        stmt = select(ApiKeyDomain).where(
            ApiKeyDomain.api_key_id == api_key_id,
            ApiKeyDomain.customer_id == customer_id,
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def update_domain(
        self, domain_id: UUID, domain_name: str, customer_id: UUID
    ) -> ApiKeyDomain:
        """Обновить имя разрешенного домена с предварительной нормализацией."""
        stmt = select(ApiKeyDomain).where(
            ApiKeyDomain.id == domain_id, ApiKeyDomain.customer_id == customer_id
        )
        result = await self.db.execute(stmt)
        db_domain = result.scalar_one_or_none()

        if not db_domain:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Домен не найден"
            )

        normalized_domain = _extract_domain_from_url(domain_name)
        if not normalized_domain:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Некорректный формат имени домена",
            )

        db_domain.domain_name = normalized_domain
        await self.db.commit()
        await self.db.refresh(db_domain)
        return db_domain

    async def remove_domain(self, domain_id: UUID, customer_id: UUID) -> None:
        """Удалить домен из белого списка."""
        stmt = delete(ApiKeyDomain).where(
            ApiKeyDomain.id == domain_id, ApiKeyDomain.customer_id == customer_id
        )
        result = await self.db.execute(stmt)
        if result.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Домен не найден"
            )
        await self.db.commit()
