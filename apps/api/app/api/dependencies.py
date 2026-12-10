"""
Модуль общих зависимостей (Dependency Injection) приложения.

Предоставляет фабрики и функции-стражники для FastAPI, используемые
для проверки JWT токенов, авторизации ролей и работы со слоем данных.
"""

from typing import AsyncGenerator, Awaitable, Callable
from uuid import UUID
import jwt
from fastapi import Depends, HTTPException, status, Header, Request
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from urllib.parse import urlparse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.capabilities import Capability, role_has_capability
from app.db.session import SessionLocal
from app.models.phase2 import User, ApiKey, ApiKeyDomain
from app.integrations.storage.factory import get_storage_client
from app.services.knowledge import KnowledgeService
from app.services.price_import.service import PriceImportService
from app.core.security import verify_widget_api_key

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Фабрика сессий базы данных."""
    async with SessionLocal() as session:
        yield session


async def get_current_user(
    db: AsyncSession = Depends(get_db), token: str = Depends(oauth2_scheme)
) -> User:
    """Извлекает и валидирует токен, возвращая объект User."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except InvalidTokenError:
        raise credentials_exception

    try:
        db_user_id = UUID(user_id)
    except ValueError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == db_user_id))
    user = result.scalars().first()
    if user is None:
        raise credentials_exception
    # Статус проверяется по БД на КАЖДЫЙ запрос, а не читается из JWT:
    # отключённый сотрудник теряет доступ сразу, не дожидаясь истечения
    # уже выданного токена. Это же покрывает все защищённые эндпоинты
    # (require_admin, require_capability и т.д. строятся на этой функции).
    if not user.can_authenticate:
        raise credentials_exception
    return user


async def get_current_customer_id(
    current_user: User = Depends(get_current_user),
) -> UUID:
    return current_user.customer_id


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Защита: только для роли admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions. Admin role required.",
        )
    return current_user


def require_capability(capability: Capability) -> Callable[..., Awaitable[User]]:
    """Фабрика зависимостей: разрешает доступ только пользователям,
    чья роль обладает переданной capability.

    Единая точка серверной проверки прав — используется вместо
    точечных проверок `current_user.role == "..."` в роутерах.
    Отсутствие нужной capability всегда даёт 403, а не 401/404,
    независимо от того, какая это роль.

    Пример:
        @router.post("/agents", ...)
        async def create_agent(
            _: User = Depends(require_capability(Capability.AGENTS_MANAGE)),
        ): ...
    """

    async def _checker(current_user: User = Depends(get_current_user)) -> User:
        if not role_has_capability(current_user.role, capability):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required capability: {capability.value}",
            )
        return current_user

    return _checker


def get_knowledge_service(
    db: AsyncSession = Depends(get_db), storage_client=Depends(get_storage_client)
) -> KnowledgeService:
    """Фабрика для автоматической сборки и внедрения KnowledgeService."""
    return KnowledgeService(
        db_session=db,
        storage_client=storage_client,
        max_file_size=settings.KNOWLEDGE_MAX_FILE_SIZE,
        allowed_extensions=settings.KNOWLEDGE_ALLOWED_EXTENSIONS,
    )


def get_price_import_service(
    db: AsyncSession = Depends(get_db), storage_client=Depends(get_storage_client)
) -> PriceImportService:
    """Фабрика сервиса импорта прайса из .xlsx."""
    return PriceImportService(db=db, storage_client=storage_client)


class WidgetAuthContext(BaseModel):
    """Контекст безопасности виджета, сформированный на стороне сервера.

    Служит защищенным паспортом запроса для будущих эндпоинтов чатов.
    Все поля строго обязательны к заполнению (используется Field(...)).
    """

    customer_id: UUID = Field(..., description="ID организации (тенанта)")
    agent_id: UUID = Field(..., description="ID целевого ИИ-агента")


def _extract_domain_from_url(url: str | None) -> str | None:
    """Вспомогательная функция для извлечения чистого hostname из Origin или Referer.

    Приводит к нижнему регистру, убирает схему, порты и пути.
    """
    if not url:
        return None
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    hostname = parsed.hostname

    return hostname.lower() if hostname else None


async def get_widget_context(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_widget_api_key: str = Header(None, alias="X-Widget-API-Key"),
) -> WidgetAuthContext:
    """Валидирует API-ключ виджета за O(1) через public_id и проверяет белый список доменов.

    Извлекает Origin/Referer и возвращает строго типизированный контекст WidgetAuthContext.
    """
    if not x_widget_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing API Key"
        )

    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing Origin or Referer header",
        )

    request_domain = _extract_domain_from_url(origin)
    if not request_domain:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid origin or referer format",
        )

    parts = x_widget_api_key.split("_")
    if len(parts) != 4 or parts[0] != "wgt" or parts[1] != "live":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key format"
        )

    public_id = parts[2]
    secret_part = parts[3]

    stmt = select(ApiKey).where(ApiKey.public_id == public_id)
    result = await db.execute(stmt)
    api_key_record = result.scalar_one_or_none()

    if not api_key_record:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key"
        )

    if not verify_widget_api_key(secret_part, api_key_record.key_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key"
        )

    domain_stmt = select(ApiKeyDomain).where(
        ApiKeyDomain.customer_id == api_key_record.customer_id,
        ApiKeyDomain.api_key_id == api_key_record.id,
        ApiKeyDomain.domain_name == request_domain,
    )
    domain_result = await db.execute(domain_stmt)
    if not domain_result.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Domain not whitelisted"
        )

    return WidgetAuthContext(
        customer_id=api_key_record.customer_id, agent_id=api_key_record.agent_id
    )


async def get_effective_customer_id(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UUID:
    """
    Получает customer_id с учетом tenant переключения для админа.

    Проверки:
    1. Аутентификация (через get_current_user)
    2. Авторизация (только админ может переключать tenant)
    3. Валидация UUID
    4. Существование tenant в БД
    """
    if current_user.role != "admin":
        return current_user.customer_id

    tenant_id = request.headers.get("X-Tenant-ID")

    if not tenant_id:
        return current_user.customer_id

    try:
        tenant_uuid = UUID(tenant_id)
    except ValueError:
        return current_user.customer_id

    from app.services.customer_account import CustomerAccountService

    service = CustomerAccountService(db)
    account = await service.get(tenant_uuid)

    if account is None:
        return current_user.customer_id

    return tenant_uuid
