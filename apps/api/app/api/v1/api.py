"""
Главный роутер API v1.
Объединяет все роутеры версии v1.
"""

from fastapi import APIRouter

from app.api.v1.routers import health

# Создаем главный роутер для v1
api_router = APIRouter()

# Регистрируем роутеры
api_router.include_router(health.router)

# Здесь будут подключаться другие роутеры
