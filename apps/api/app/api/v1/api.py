"""
Главный роутер API v1.
Объединяет все роутеры версии v1.
"""

from fastapi import APIRouter

from app.api.v1.routers import health
from app.api.v1.routers.auth import login
from app.api.v1.routers.auth import me
from app.api.v1.routers.auth import invite
from app.api.v1.routers import managers
from app.api.v1.routers import customer_account
from app.api.v1.routers import agent
from app.api.v1.routers import prompt_template
from app.api.v1.routers import llm_provider_config
from app.api.v1.routers.knowledge import documents
from app.api.v1.routers.knowledge import search
from app.api.v1.routers.api_keys import keys
from app.api.v1.routers.api_keys import domains
from app.api.v1.routers import products
from app.api.v1.routers import services
from app.api.v1.routers import prices
from app.api.v1.routers import dialogs
from app.api.v1.routers import telegram
from app.api.v1.routers import telegram_connection
from app.api.v1.routers import widget
from app.api.v1.routers.orders import orders_router, escalations_router
from app.api.v1.routers import tasks

api_router = APIRouter()

api_router.include_router(health.router)

api_router.include_router(login.router, prefix="/auth")
api_router.include_router(me.router, prefix="/auth")
api_router.include_router(invite.router, prefix="/auth")
api_router.include_router(documents.router)
api_router.include_router(search.router)

api_router.include_router(products.router)
api_router.include_router(services.router)
api_router.include_router(prices.router)

api_router.include_router(customer_account.router)
api_router.include_router(managers.router)
api_router.include_router(agent.router)
api_router.include_router(prompt_template.router)
api_router.include_router(llm_provider_config.router)

api_router.include_router(keys.router, prefix="/widget-access/keys")
api_router.include_router(domains.router, prefix="/widget-access/domains")

api_router.include_router(dialogs.router)

api_router.include_router(telegram.router)
api_router.include_router(telegram_connection.router)
api_router.include_router(widget.router)

api_router.include_router(orders_router)
api_router.include_router(escalations_router)

api_router.include_router(tasks.router)
