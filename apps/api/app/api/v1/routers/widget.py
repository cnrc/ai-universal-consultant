import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from pydantic import BaseModel, Field
from typing import List, Literal, cast

from app.db.session import SessionLocal
from app.services.chat import ChatService
from app.services.agent import AgentService
from app.api.dependencies import get_widget_context, WidgetAuthContext
from app.services.escalation import EscalationService

# Настраиваем логгер для логирования непредвиденных ошибок бэкенда
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/widget", tags=["Widget Public API"])


class WidgetInitIn(BaseModel):
    visitor_id: str = Field(
        ..., max_length=64, description="ID посетителя из localStorage виджета"
    )


class WidgetMessageOut(BaseModel):
    id: UUID
    role: Literal["user", "assistant", "system"]
    content: str


class WidgetInitOut(BaseModel):
    dialog_id: UUID
    status: Literal["active", "escalated", "closed"] = "active"
    history: List[WidgetMessageOut]


class WidgetMessageIn(BaseModel):
    dialog_id: UUID
    visitor_id: str = Field(..., max_length=64)
    content: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Текст сообщения пользователя (до 2000 символов)",
    )


async def get_db_session():
    async with SessionLocal() as session:
        yield session


@router.post("/chat/init", response_model=WidgetInitOut)
async def initialize_chat(
    payload: WidgetInitIn,
    context: WidgetAuthContext = Depends(get_widget_context),
    session: AsyncSession = Depends(get_db_session),
):
    service = ChatService(session, context.customer_id)

    # Исправление: Строго хардкодим платформу как "web_widget", защищая лида от подмены
    WIDGET_PLATFORM = "web_widget"

    lead = await service.get_or_create_lead(
        external_id=payload.visitor_id,
        platform=WIDGET_PLATFORM,
        name=f"Visitor {payload.visitor_id[:8]}",
    )

    dialog = await service.get_or_create_active_dialog(
        agent_id=context.agent_id, lead_id=lead.id, platform=WIDGET_PLATFORM
    )

    messages = await service.get_dialog_messages(dialog.id)
    await service.commit()

    history = [
        WidgetMessageOut(
            id=m.id,
            role=cast(Literal["user", "assistant", "system"], m.role),
            content=m.content,
        )
        for m in messages
    ]

    return WidgetInitOut(
        dialog_id=dialog.id,
        status=cast(Literal["active", "escalated", "closed"], dialog.status),
        history=history,
    )


@router.post("/chat/message", response_model=WidgetMessageOut)
async def handle_message(
    payload: WidgetMessageIn,
    context: WidgetAuthContext = Depends(get_widget_context),
    session: AsyncSession = Depends(get_db_session),
):
    chat_service = ChatService(session, context.customer_id)
    agent_service = AgentService(
        session, context.customer_id, chat_service=chat_service
    )

    dialog = await chat_service.get_dialog(payload.dialog_id)
    if not dialog:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Диалог не найден.",
        )

    if dialog.agent_id != context.agent_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ к чужому диалогу заблокирован.",
        )

    lead = await chat_service.get_lead(dialog.lead_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Посетитель для данного диалога не найден.",
        )
    if lead.external_id != payload.visitor_id or lead.platform != "web_widget":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Идентификатор или площадка посетителя не соответствуют владельцу диалога.",
        )
    if dialog.status == "escalated":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Диалог переведен на оператора. Отправка сообщений заблокирована.",
        )
    history_dicts = await chat_service.get_dialog_history_dicts(
        payload.dialog_id, max_messages=20
    )
    await chat_service.append_message(
        dialog_id=payload.dialog_id, role="user", content=payload.content
    )
    try:
        ai_response = await agent_service.reply(
            agent_id=context.agent_id,
            message=payload.content,
            dialog_history=history_dicts,
        )
        reply_text = getattr(
            ai_response, "answer", getattr(ai_response, "content", str(ai_response))
        )
        is_escalated = getattr(ai_response, "need_escalation", False)

    except (RuntimeError, ValueError, AttributeError) as integration_err:
        logger.warning(f"Ошибка внешнего ИИ-провайдера: {str(integration_err)}")
        reply_text = (
            "Извините, возникли временные трудности при связи с ИИ-провайдером."
        )
        is_escalated = False

    except Exception:
        logger.exception("Критическая ошибка бэкенда во время генерации ответа")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Внутренняя ошибка сервера при обработке сообщения.",
        )
    if is_escalated:
        await chat_service.escalate_dialog(payload.dialog_id)
        escalation_service = EscalationService(session, context.customer_id)
        escalation = await escalation_service.create_escalation(
            dialog_id=payload.dialog_id,
            lead_id=lead.id,
            agent_id=context.agent_id,
            reason=payload.content[:200],
        )
        await escalation_service.commit()
        escalation_service.schedule_notifications(escalation.id)
        
        reply_text = "Переключаю вас на специалиста поддержки. Пожалуйста, подождите, менеджер уже изучает ваш вопрос."

    bot_msg = await chat_service.append_message(
        dialog_id=payload.dialog_id, role="assistant", content=reply_text
    )

    await chat_service.commit()

    return WidgetMessageOut(
        id=bot_msg.id,
        role=cast(Literal["user", "assistant", "system"], bot_msg.role),
        content=bot_msg.content,
    )
