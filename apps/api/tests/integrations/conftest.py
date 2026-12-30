"""Фикстуры для интеграционных тестов — engine без pool_pre_ping."""

from collections.abc import AsyncGenerator, Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.api.dependencies import get_db
from app.core.config import settings
from app.main import app


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def integration_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Тестовый engine с NullPool."""
    if "test" not in settings.TEST_DATABASE_URL:
        pytest.fail("Integration tests must run only against test database. ")
    engine = create_async_engine(
        settings.TEST_DATABASE_URL,
        pool_pre_ping=False,
        poolclass=NullPool,
    )
    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(integration_session_factory):
    """Фабрика сессий — тест сам управляет lifecycle через async with."""
    return integration_session_factory


@pytest.fixture
def integration_session_factory(
    integration_engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Фабрика сессий, привязанная к тестовому engine."""
    return async_sessionmaker(
        bind=integration_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest.fixture(autouse=True)
async def _integration_cleanup(
    integration_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[None]:
    """Очистка всех тестовых таблиц и in-memory rate limiter перед тестом."""
    from app.core.rate_limit import webhook_rate_limiter

    webhook_rate_limiter.reset()
    async with integration_session_factory() as session:
        tables = (
            "notification_log",
            "order_item",
            "telegram_manager_escalation_selection",
            "escalation_event",
            "preliminary_order",
            "notification_target",
            "telegram_processed_update",
            "telegram_webhook_removal",
            "telegram_bot_config",
            "dialog_message",
            "dialog",
            "lead",
            "price_item",
            "product",
            "service",
            "api_key_domain",
            "api_key",
            "agent",
            "prompt_template",
            "llm_provider_config",
            "knowledge_chunk",
            "pipeline_outbox",
            "knowledge_document",
            "background_task",
            "user_invite",
            "user",
            "customer_account",
        )
        for table in tables:
            await session.execute(text(f'DELETE FROM "{table}"'))
        await session.commit()
    yield


@pytest.fixture
def api_client(
    integration_session_factory: async_sessionmaker[AsyncSession],
) -> Generator[TestClient, None, None]:
    """TestClient, у которого get_db() отдаёт сессию тестовой БД (NullPool).

    Реальная БД без mock execute — для проверки транзакций, ограничений и
    tenant isolation на настоящих данных.
    """

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with integration_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    mock_conn = AsyncMock()
    mock_conn.execute = AsyncMock(return_value=None)
    mock_engine = MagicMock()
    mock_engine.connect = MagicMock(
        return_value=AsyncMock(
            __aenter__=AsyncMock(return_value=mock_conn),
            __aexit__=AsyncMock(return_value=False),
        )
    )
    mock_engine.dispose = AsyncMock()

    with patch("app.db.engine", mock_engine):
        with TestClient(app) as test_client:
            yield test_client

    app.dependency_overrides.pop(get_db, None)
