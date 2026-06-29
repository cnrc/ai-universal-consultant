"""
Главный роутер API v1.
Объединяет все роутеры версии v1.
"""

from fastapi import APIRouter

from app.api.v1.routers import health
from app.api.v1.routers.auth import login, me
from app.api.v1.routers.knowledge import documents
from app.api.v1.routers.api_keys import keys, domains

# Создаем главный роутер для v1
api_router = APIRouter()

# Регистрируем роутеры
api_router.include_router(health.router)

api_router.include_router(login.router, prefix="/auth")
api_router.include_router(me.router, prefix="/auth")
api_router.include_router(documents.router)
api_router.include_router(keys.router, prefix="/widget-access/keys")
api_router.include_router(domains.router, prefix="/widget-access/domains")

# Здесь будут подключаться другие роутеры
