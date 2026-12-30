"""Управление подключением Telegram-бота к агенту (админ-панель).

Все эндпоинты работают в рамках effective tenant и требуют capability
integrations.manage. Агент другой организации для них не существует (404).

Bot Token передаётся ТОЛЬКО в теле запроса (никогда в URL/query) и нигде
не возвращается: ответы содержат masked state. Неожиданные ошибки
превращаются в безопасный 500 без текста исключения/секретов в логах.
"""

from collections.abc import Awaitable, Callable
from typing import TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.core.logging import get_logger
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

logger = get_logger(__name__)


class TelegramConnectionRoute(APIRoute):
    """Безопасный 422 только для credential-эндпоинтов подключения.

    Стандартный обработчик FastAPI/Pydantic кладёт в ``input`` исходное
    значение поля — для ``bot_token`` это мог быть введённый токен при неверном
    типе JSON. Перехватываем ошибку валидации на уровне роутера (не меняя
    глобальные обработчики приложения) и возвращаем только loc/type/безопасный
    текст.
    """

    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await original(request)
            except RequestValidationError as exc:
                safe_errors = []
                for error in exc.errors():
                    loc = [
                        part if isinstance(part, (str, int)) else str(part)
                        for part in (error.get("loc") or ())
                    ]
                    safe_errors.append(
                        {
                            "loc": loc,
                            "msg": "Некорректный формат запроса",
                            "type": str(error.get("type") or "value_error"),
                        }
                    )
                return JSONResponse(status_code=422, content={"detail": safe_errors})

        return handler


router = APIRouter(
    prefix="/telegram/agents",
    tags=["Telegram connection"],
    route_class=TelegramConnectionRoute,
)

T = TypeVar("T")


def _http_error(exc: TelegramConnectionError) -> HTTPException:
    # detail — строка, как у остальных API: frontend показывает её как есть.
    return HTTPException(status_code=exc.status_code, detail=exc.message)


async def _run(
    db: AsyncSession,
    operation: Callable[[], Awaitable[T]],
) -> T:
    try:
        return await operation()
    except TelegramConnectionError as exc:
        raise _http_error(exc) from None
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - не отдаём наружу текст исключения
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.error(
            "telegram_connection_unexpected_error",
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Внутренняя ошибка при работе с Telegram-подключением.",
        ) from None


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
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).get_state(agent_id),
    )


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
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).check_token(
            agent_id, data.bot_token.get_secret_value()
        ),
    )


@router.put(
    "/{agent_id}/connection",
    summary="Подключить или заменить Telegram-бота",
    description="Проверяет токен (getMe), сохраняет его в зашифрованном виде и "
    "настраивает webhook. Невалидный токен не сохраняется. При замене прежний "
    "рабочий бот остаётся подключён, пока webhook нового бота не подтверждён.",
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
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).connect(
            agent_id,
            data.bot_token.get_secret_value(),
            operation_id=data.operation_id,
        ),
    )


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
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).configure_webhook(
            agent_id
        ),
    )


@router.post(
    "/{agent_id}/connection/webhook/verify",
    summary="Проверить фактический webhook в Telegram",
    description="Вызывает getWebhookInfo и обновляет сохранённое состояние: "
    "подтверждает активный webhook, обнаруживает его удаление/подмену URL "
    "или отзыв токена. Также завершает/отменяет зависшую замену бота.",
    response_model=TelegramConnectionState,
)
async def verify_webhook(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).verify_webhook(
            agent_id
        ),
    )


@router.post(
    "/{agent_id}/connection/pending/cancel",
    summary="Отменить незавершённую замену Telegram-бота",
    description="Безопасно отменяет зависшую замену/переподключение: "
    "прежний рабочий бот сохраняется, webhook отменяемого pending-бота "
    "ставится в очередь снятия.",
    response_model=TelegramConnectionState,
)
async def cancel_pending_connection(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).cancel_pending(
            agent_id
        ),
    )


@router.delete(
    "/{agent_id}/connection",
    summary="Отключить Telegram-бота",
    description="Снимает webhook в Telegram и только после подтверждения "
    "удаляет сохранённый токен. При временной ошибке Telegram токен остаётся "
    "для повтора; отозванный токен считается уже недействующим.",
    response_model=TelegramConnectionState,
)
async def disconnect_bot(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    actor: User = Depends(require_capability(Capability.INTEGRATIONS_MANAGE)),
) -> TelegramConnectionState:
    return await _run(
        db,
        lambda: TelegramConnectionService(db, customer_id, actor).disconnect(agent_id),
    )
