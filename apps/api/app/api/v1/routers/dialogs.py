from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_manager_or_admin,
)
from app.models.phase2 import User
from app.schemas.chat import (
    DialogResponse,
    DialogDetailResponse,
    DialogMessageResponse,
    DialogListResponse,
    LeadResponse,
)
from app.services.chat import ChatService

router = APIRouter(
    prefix="/dialogs",
    tags=["Dialogs"],
)


@router.get(
    "/",
    summary="Список диалогов",
    response_model=DialogListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_dialogs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    status: Optional[str] = Query(None, pattern=r"^(active|closed|escalated)?$"),
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_manager_or_admin),
) -> DialogListResponse:
    service = ChatService(db, customer_id)
    dialogs = await service.list_dialogs(skip=skip, limit=limit, status=status)
    total = await service.count_dialogs(status=status)
    return DialogListResponse(
        items=[DialogResponse.model_validate(d) for d in dialogs],
        total=total,
    )


@router.get(
    "/{dialog_id}",
    summary="Получить диалог с сообщениями",
    response_model=DialogDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_dialog(
    dialog_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_manager_or_admin),
) -> DialogDetailResponse:
    service = ChatService(db, customer_id)
    dialog = await service.get_dialog(dialog_id)
    if dialog is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dialog not found",
        )
    messages = await service.get_dialog_messages(dialog_id)
    lead = await service.get_lead(dialog.lead_id)
    return DialogDetailResponse(
        **DialogResponse.model_validate(dialog).model_dump(),
        messages=[DialogMessageResponse.model_validate(m) for m in messages],
        lead=LeadResponse.model_validate(lead) if lead else None,
    )


@router.get(
    "/{dialog_id}/messages",
    summary="Сообщения диалога",
    response_model=list[DialogMessageResponse],
    status_code=status.HTTP_200_OK,
)
async def get_dialog_messages(
    dialog_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_manager_or_admin),
) -> list[DialogMessageResponse]:
    service = ChatService(db, customer_id)
    dialog = await service.get_dialog(dialog_id)
    if dialog is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dialog not found",
        )
    messages = await service.get_dialog_messages(dialog_id)
    return [DialogMessageResponse.model_validate(m) for m in messages]
