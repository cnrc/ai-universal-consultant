from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from pydantic import BaseModel, Field
from typing import List, Literal, cast  # <-- Добавлен cast

from app.db.session import SessionLocal
from app.services.chat import ChatService
from app.services.agent import AgentService
from app.api.dependencies import get_widget_context, WidgetAuthContext

router = APIRouter(prefix="/widget", tags=["Widget Public API"])


class WidgetInitIn(BaseModel):
    visitor_id: str = Field(..., description="ID посетителя из localStorage виджета")
    platform: str = "web_widget"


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
    visitor_id: str
    content: str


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

    lead = await service.get_or_create_lead(
        external_id=payload.visitor_id,
        platform=payload.platform,
        name=f"Visitor {payload.visitor_id[:8]}",
    )

    dialog = await service.get_or_create_active_dialog(
        agent_id=context.agent_id, lead_id=lead.id, platform=payload.platform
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

    await chat_service.append_message(
        dialog_id=payload.dialog_id, role="user", content=payload.content
    )

    dialog = await chat_service.get_dialog(payload.dialog_id)
    if dialog and dialog.status == "escalated":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Диалог переведен на оператора. Отправка сообщений заблокирована.",
        )

    history_dicts = await chat_service.get_dialog_history_dicts(
        payload.dialog_id, max_messages=20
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

        if is_escalated:
            await chat_service.escalate_dialog(payload.dialog_id)
            reply_text = "Переключаю вас на специалиста поддержки. Пожалуйста, подождите, менеджер уже изучает ваш вопрос."

    except Exception as e:
        print(f"[AGENT SERVICE ERROR] Ошибка генерации: {str(e)}")
        reply_text = (
            "Извините, возникли временные трудности при связи с ИИ-провайдером."
        )

    bot_msg = await chat_service.append_message(
        dialog_id=payload.dialog_id, role="assistant", content=reply_text
    )

    await chat_service.commit()

    return WidgetMessageOut(
        id=bot_msg.id,
        role=cast(Literal["user", "assistant", "system"], bot_msg.role),
        content=bot_msg.content,
    )
