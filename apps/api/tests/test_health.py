"""
Smoke tests for health check endpoints.
"""
import pytest
from fastapi import status


class TestHealthEndpoints:
    """Тесты для health check endpoints."""
    
    def test_root_health_endpoint(self, client):
        """
        Тест корневого health endpoint.
        
        GET /health должен возвращать 200 и базовую информацию о приложении.
        """
        response = client.get("/health")
        
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert "status" in data
        assert data["status"] == "ok"
        assert "app" in data
        assert "version" in data
    
    def test_api_v1_health_endpoint(self, client):
        """
        Тест health endpoint в API v1.
        
        GET /api/v1/health должен возвращать 200 и детальную информацию.
        """
        response = client.get("/api/v1/health")
        
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert "status" in data
        assert data["status"] == "ok"
        assert "app_name" in data
        assert "version" in data
        assert "environment" in data
        assert "timestamp" in data
    
    def test_health_endpoints_response_structure(self, client):
        """
        Тест структуры ответов health endpoints.
        
        Проверяет, что оба endpoint возвращают корректную структуру данных.
        """
        # Root health
        root_response = client.get("/health")
        root_data = root_response.json()
        
        assert isinstance(root_data, dict)
        assert isinstance(root_data["status"], str)
        assert isinstance(root_data["app"], str)
        assert isinstance(root_data["version"], str)
        
        # API v1 health
        v1_response = client.get("/api/v1/health")
        v1_data = v1_response.json()
        
        assert isinstance(v1_data, dict)
        assert isinstance(v1_data["status"], str)
        assert isinstance(v1_data["app_name"], str)
        assert isinstance(v1_data["version"], str)
        assert isinstance(v1_data["environment"], str)
        assert isinstance(v1_data["timestamp"], str)
    
    def test_health_endpoints_availability(self, client):
        """
        Тест доступности health endpoints.
        
        Проверяет, что оба endpoint отвечают быстро и без ошибок.
        """
        endpoints = ["/health", "/api/v1/health"]
        
        for endpoint in endpoints:
            response = client.get(endpoint)
            assert response.status_code == status.HTTP_200_OK
            assert response.elapsed.total_seconds() < 1.0  # Должен отвечать быстро
