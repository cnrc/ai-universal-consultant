"""Управление подключением Telegram-бота к агенту (админ-панель).

Все эндпоинты работают в рамках effective tenant и требуют capability
integrations.manage. Агент другой организации для них не существует (404).

Bot Token передаётся ТОЛЬКО в теле запроса (никогда в URL/query) и нигде
не возвращается: ответы содержат masked state.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.models.phase2 import User
from app.schemas.telegram_connection import (
    TelegramConnectionState,
    TelegramTokenCheckResponse,
    TelegramTokenRequest,
)
from app.services.telegram_connection import (
    TelegramConnectionError,
    TelegramConnectionService,
)

router = APIRouter(prefix="/telegram/agents", tags=["Telegram connection"])


def _http_error(exc: TelegramConnectionError) -> HTTPException:
    # detail — строка, как у остальных API: frontend показывает её как есть.
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get(
    "/{agent_id}/connection",
    summary="Состояние подключения Telegram-бота",
    description="Masked state: данные бота, состояние webhook и последняя "
    "ошибка настройки. Токен не возвращается.",
    response_model=TelegramConnectionState,
)
async def get_connection(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    try:
        return await TelegramConnectionService(db, customer_id, actor).get_state(
            agent_id
        )
    except TelegramConnectionError as exc:
        raise _http_error(exc)


@router.post(
    "/{agent_id}/connection/check",
    summary="Проверить Bot Token",
    description="Проверяет токен методом getMe и возвращает данные бота. "
    "Ничего не сохраняет.",
    response_model=TelegramTokenCheckResponse,
)
async def check_token(
    agent_id: UUID,
    data: TelegramTokenRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramTokenCheckResponse:
    try:
        return await TelegramConnectionService(db, customer_id, actor).check_token(
            agent_id, data.bot_token.get_secret_value()
        )
    except TelegramConnectionError as exc:
        raise _http_error(exc)


@router.put(
    "/{agent_id}/connection",
    summary="Подключить или заменить Telegram-бота",
    description="Проверяет токен (getMe), сохраняет его в зашифрованном виде и "
    "настраивает webhook. Невалидный токен не сохраняется. Если агент уже "
    "подключён к боту, токен заменяется.",
    response_model=TelegramConnectionState,
    status_code=status.HTTP_200_OK,
)
async def connect_bot(
    agent_id: UUID,
    data: TelegramTokenRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    try:
        return await TelegramConnectionService(db, customer_id, actor).connect(
            agent_id, data.bot_token.get_secret_value()
        )
    except TelegramConnectionError as exc:
        raise _http_error(exc)


@router.post(
    "/{agent_id}/connection/webhook",
    summary="Повторно настроить webhook",
    description="Повторяет setWebhook по сохранённому токену (например, после "
    "исправления публичного адреса приложения).",
    response_model=TelegramConnectionState,
)
async def configure_webhook(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    try:
        return await TelegramConnectionService(
            db, customer_id, actor
        ).configure_webhook(agent_id)
    except TelegramConnectionError as exc:
        raise _http_error(exc)


@router.delete(
    "/{agent_id}/connection",
    summary="Отключить Telegram-бота",
    description="Снимает webhook в Telegram и удаляет сохранённый токен.",
    response_model=TelegramConnectionState,
)
async def disconnect_bot(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    try:
        return await TelegramConnectionService(db, customer_id, actor).disconnect(
            agent_id
        )
    except TelegramConnectionError as exc:
        raise _http_error(exc)
