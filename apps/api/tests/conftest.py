"""
Pytest configuration and fixtures.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    """
    Fixture для тестового клиента FastAPI.

    Подменяет app.db.engine, чтобы проверка подключения к БД в lifespan
    не требовала запущенного PostgreSQL. Мок-engine успешно выполняет
    SELECT 1 при старте и корректно закрывается при остановке.

    Yields:
        TestClient: Синхронный тестовый клиент для FastAPI
    """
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
