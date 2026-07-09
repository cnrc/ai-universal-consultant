from typing import List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.chat import (
    LeadRepository,
    DialogRepository,
    DialogMessageRepository,
)
from app.models.chat import Lead, Dialog, DialogMessage, _ALLOWED_ROLES


class ChatService:
    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._session = session
        self._customer_id = customer_id
        self._lead_repo = LeadRepository(session, customer_id)
        self._dialog_repo = DialogRepository(session, customer_id)
        self._message_repo = DialogMessageRepository(session, customer_id)

    async def create_lead(
        self, external_id: str, platform: str, name: Optional[str] = None
    ) -> Lead:
        lead = await self._lead_repo.create(
            {
                "external_id": external_id,
                "platform": platform,
                "name": name,
            }
        )
        return lead

    async def get_lead_by_external_id(
        self, external_id: str, platform: str
    ) -> Optional[Lead]:
        return await self._lead_repo.get_by_external_id(external_id, platform)

    async def get_or_create_lead(
        self, external_id: str, platform: str, name: Optional[str] = None
    ) -> Lead:
        lead = await self._lead_repo.get_by_external_id(external_id, platform)
        if lead is not None:
            return lead
        return await self._lead_repo.create(
            {
                "external_id": external_id,
                "platform": platform,
                "name": name,
            }
        )

    async def create_dialog(
        self,
        agent_id: UUID,
        lead_id: UUID,
        platform: str,
        status: str = "active",
    ) -> Dialog:
        return await self._dialog_repo.create(
            {
                "agent_id": agent_id,
                "lead_id": lead_id,
                "platform": platform,
                "status": status,
            }
        )

    async def get_active_dialog(
        self, lead_id: UUID, agent_id: UUID
    ) -> Optional[Dialog]:
        return await self._dialog_repo.get_active_dialog(lead_id, agent_id)

    async def get_or_create_active_dialog(
        self, agent_id: UUID, lead_id: UUID, platform: str
    ) -> Dialog:
        dialog = await self._dialog_repo.get_active_dialog(lead_id, agent_id)
        if dialog is not None:
            return dialog
        return await self._dialog_repo.create(
            {
                "agent_id": agent_id,
                "lead_id": lead_id,
                "platform": platform,
                "status": "active",
            }
        )

    async def append_message(
        self,
        dialog_id: UUID,
        role: str,
        content: str,
        message_metadata: Optional[dict] = None,
    ) -> DialogMessage:
        if role not in _ALLOWED_ROLES:
            raise ValueError(f"Invalid role: '{role}'. Must be one of {_ALLOWED_ROLES}")
        return await self._message_repo.create(
            {
                "dialog_id": dialog_id,
                "role": role,
                "content": content,
                "message_metadata": message_metadata,
            }
        )

    async def get_dialog_messages(self, dialog_id: UUID) -> List[DialogMessage]:
        return await self._message_repo.list_by_dialog(dialog_id)

    async def get_dialog(self, dialog_id: UUID) -> Optional[Dialog]:
        return await self._dialog_repo.get(dialog_id)

    async def get_lead(self, lead_id: UUID) -> Optional[Lead]:
        return await self._lead_repo.get(lead_id)

    async def close_dialog(self, dialog_id: UUID) -> Optional[Dialog]:
        return await self._dialog_repo.close_dialog(dialog_id)

    async def escalate_dialog(self, dialog_id: UUID) -> Optional[Dialog]:
        dialog = await self._dialog_repo.escalate_dialog(dialog_id)
        if dialog is not None:
            self._notify_escalation(dialog)
        return dialog

    def _notify_escalation(self, dialog: Dialog) -> None:
        pass

    async def list_dialogs(
        self,
        skip: int = 0,
        limit: int = 100,
        status: Optional[str] = None,
    ) -> list[Dialog]:
        filters = {}
        if status is not None:
            filters["status"] = status
        return await self._dialog_repo.list_paginated(skip=skip, limit=limit, **filters)

    async def count_dialogs(self, status: Optional[str] = None) -> int:
        filters = {}
        if status is not None:
            filters["status"] = status
        return await self._dialog_repo.count(**filters)

    async def get_dialog_history_dicts(
        self, dialog_id: UUID, max_messages: int = 20
    ) -> List[dict]:
        messages = await self._message_repo.list_by_dialog(dialog_id)
        return [
            {"role": m.role, "content": m.content} for m in messages[-max_messages:]
        ]

    async def commit(self) -> None:
        await self._session.commit()
