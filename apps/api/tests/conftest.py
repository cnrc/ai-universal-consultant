"""
Pytest configuration and fixtures.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    """
    Fixture для тестового клиента FastAPI.
    
    Yields:
        TestClient: Синхронный тестовый клиент для FastAPI
    """
    with TestClient(app) as test_client:
        yield test_client
