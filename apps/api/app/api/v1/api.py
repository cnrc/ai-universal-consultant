"""
Главный роутер API v1.
Объединяет все роутеры версии v1.
"""

from fastapi import APIRouter

from app.api.v1.routers import health
from app.api.v1.routers.auth import login
from app.api.v1.routers.auth import me
from app.api.v1.routers.knowledge import documents

# Создаем главный роутер для v1
api_router = APIRouter()

# Регистрируем роутеры
api_router.include_router(health.router)

api_router.include_router(login.router, prefix="/auth")
api_router.include_router(me.router, prefix="/auth")
api_router.include_router(documents.router)

# Здесь будут подключаться другие роутеры
