from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.models.chat import Lead, Dialog, DialogMessage
from app.services.chat import ChatService
from app.services.agent import AgentService
from app.schemas.agent import AgentReplyResponse

pytestmark = pytest.mark.unit


@pytest.fixture
def customer_id() -> UUID:
    return uuid4()


@pytest.fixture
def agent_id() -> UUID:
    return uuid4()


@pytest.fixture
def lead_id() -> UUID:
    return uuid4()


@pytest.fixture
def dialog_id() -> UUID:
    return uuid4()


@pytest.fixture
def mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.delete = AsyncMock()
    session.rollback = AsyncMock()
    return session


@pytest.fixture
def service(mock_session, customer_id) -> ChatService:
    return ChatService(mock_session, customer_id)


class TestChatService:
    async def test_create_lead(self, service: ChatService, customer_id: UUID):
        lead = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-001",
            platform="widget",
            name="Test Lead",
        )
        with patch.object(service._lead_repo, "create", return_value=lead):
            result = await service.create_lead(
                external_id="ext-001",
                platform="widget",
                name="Test Lead",
            )

        assert result.id == lead.id
        assert result.external_id == "ext-001"
        assert result.platform == "widget"
        assert result.name == "Test Lead"

    async def test_create_lead_without_name(
        self, service: ChatService, customer_id: UUID
    ):
        lead = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-002",
            platform="telegram",
            name=None,
        )
        with patch.object(service._lead_repo, "create", return_value=lead):
            result = await service.create_lead(
                external_id="ext-002",
                platform="telegram",
            )

        assert result.external_id == "ext-002"
        assert result.platform == "telegram"
        assert result.name is None

    async def test_get_lead_by_external_id_found(
        self, service: ChatService, customer_id: UUID
    ):
        lead = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-001",
            platform="widget",
            name="Test",
        )
        with patch.object(service._lead_repo, "get_by_external_id", return_value=lead):
            result = await service.get_lead_by_external_id("ext-001", "widget")

        assert result is not None
        assert result.id == lead.id

    async def test_get_lead_by_external_id_not_found(self, service: ChatService):
        with patch.object(service._lead_repo, "get_by_external_id", return_value=None):
            result = await service.get_lead_by_external_id("nonexistent", "telegram")

        assert result is None

    async def test_get_or_create_lead_existing(
        self, service: ChatService, customer_id: UUID
    ):
        existing = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-001",
            platform="widget",
            name="Existing",
        )
        with patch.object(
            service._lead_repo,
            "get_by_external_id",
            return_value=existing,
        ):
            result = await service.get_or_create_lead(
                external_id="ext-001",
                platform="widget",
                name="Existing",
            )

        assert result.id == existing.id

    async def test_get_or_create_lead_new(
        self, service: ChatService, customer_id: UUID
    ):
        new_lead = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-003",
            platform="telegram",
            name="New Lead",
        )
        with patch.object(
            service._lead_repo,
            "get_by_external_id",
            return_value=None,
        ):
            with patch.object(service._lead_repo, "create", return_value=new_lead):
                result = await service.get_or_create_lead(
                    external_id="ext-003",
                    platform="telegram",
                    name="New Lead",
                )

        assert result.id == new_lead.id
        assert result.external_id == "ext-003"

    async def test_create_dialog(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="active",
            platform="widget",
        )
        with patch.object(service._dialog_repo, "create", return_value=dialog):
            result = await service.create_dialog(
                agent_id=agent_id,
                lead_id=lead_id,
                platform="widget",
            )

        assert result.id == dialog.id
        assert result.status == "active"
        assert result.platform == "widget"

    async def test_get_active_dialog_found(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="active",
            platform="widget",
        )
        with patch.object(
            service._dialog_repo, "get_active_dialog", return_value=dialog
        ):
            result = await service.get_active_dialog(lead_id=lead_id, agent_id=agent_id)

        assert result is not None
        assert result.id == dialog.id

    async def test_get_active_dialog_not_found(
        self, service: ChatService, agent_id: UUID, lead_id: UUID
    ):
        with patch.object(service._dialog_repo, "get_active_dialog", return_value=None):
            result = await service.get_active_dialog(lead_id=lead_id, agent_id=agent_id)

        assert result is None

    async def test_get_or_create_active_dialog_existing(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        existing = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="active",
            platform="widget",
        )
        with patch.object(
            service._dialog_repo, "get_active_dialog", return_value=existing
        ):
            result = await service.get_or_create_active_dialog(
                agent_id=agent_id,
                lead_id=lead_id,
                platform="widget",
            )

        assert result.id == existing.id

    async def test_get_or_create_active_dialog_new(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        new_dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="active",
            platform="telegram",
        )
        with patch.object(service._dialog_repo, "get_active_dialog", return_value=None):
            with patch.object(service._dialog_repo, "create", return_value=new_dialog):
                result = await service.get_or_create_active_dialog(
                    agent_id=agent_id,
                    lead_id=lead_id,
                    platform="telegram",
                )

        assert result.id == new_dialog.id
        assert result.platform == "telegram"

    async def test_append_message(
        self, service: ChatService, customer_id: UUID, dialog_id: UUID
    ):
        msg = DialogMessage(
            id=uuid4(),
            customer_id=customer_id,
            dialog_id=dialog_id,
            role="user",
            content="Hello",
            message_metadata=None,
        )
        with patch.object(service._message_repo, "create", return_value=msg):
            result = await service.append_message(
                dialog_id=dialog_id,
                role="user",
                content="Hello",
            )

        assert result.id == msg.id
        assert result.role == "user"
        assert result.content == "Hello"

    async def test_append_message_invalid_role(
        self, service: ChatService, dialog_id: UUID
    ):
        with pytest.raises(ValueError, match="Invalid role"):
            await service.append_message(
                dialog_id=dialog_id,
                role="system",
                content="should fail",
            )

    async def test_append_message_with_metadata(
        self, service: ChatService, customer_id: UUID, dialog_id: UUID
    ):
        meta = {"confidence": 0.9, "intent": "greeting"}
        msg = DialogMessage(
            id=uuid4(),
            customer_id=customer_id,
            dialog_id=dialog_id,
            role="assistant",
            content="Hi!",
            message_metadata=meta,
        )
        with patch.object(service._message_repo, "create", return_value=msg):
            result = await service.append_message(
                dialog_id=dialog_id,
                role="assistant",
                content="Hi!",
                message_metadata=meta,
            )

        assert result.message_metadata == meta

    async def test_get_dialog_messages(
        self, service: ChatService, customer_id: UUID, dialog_id: UUID
    ):
        msgs = [
            DialogMessage(
                id=uuid4(),
                customer_id=customer_id,
                dialog_id=dialog_id,
                role="user",
                content="Hi",
                message_metadata=None,
            ),
            DialogMessage(
                id=uuid4(),
                customer_id=customer_id,
                dialog_id=dialog_id,
                role="assistant",
                content="Hello!",
                message_metadata=None,
            ),
        ]
        with patch.object(service._message_repo, "list_by_dialog", return_value=msgs):
            result = await service.get_dialog_messages(dialog_id)

        assert len(result) == 2
        assert result[0].role == "user"
        assert result[1].role == "assistant"

    async def test_close_dialog(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="closed",
            platform="widget",
        )
        with patch.object(service._dialog_repo, "close_dialog", return_value=dialog):
            result = await service.close_dialog(dialog.id)

        assert result is not None
        assert result.status == "closed"

    async def test_escalate_dialog(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead_id,
            status="escalated",
            platform="widget",
        )
        with patch.object(service._dialog_repo, "escalate_dialog", return_value=dialog):
            result = await service.escalate_dialog(dialog.id)

        assert result is not None
        assert result.status == "escalated"

    async def test_list_dialogs_without_status(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialogs = [
            Dialog(
                id=uuid4(),
                customer_id=customer_id,
                agent_id=agent_id,
                lead_id=lead_id,
                status="active",
                platform="widget",
            ),
        ]
        with patch.object(service._dialog_repo, "list_paginated", return_value=dialogs):
            result = await service.list_dialogs(skip=0, limit=50)

        assert len(result) == 1

    async def test_list_dialogs_with_status(
        self, service: ChatService, customer_id: UUID, agent_id: UUID, lead_id: UUID
    ):
        dialogs = [
            Dialog(
                id=uuid4(),
                customer_id=customer_id,
                agent_id=agent_id,
                lead_id=lead_id,
                status="escalated",
                platform="widget",
            ),
        ]
        with patch.object(service._dialog_repo, "list_paginated", return_value=dialogs):
            result = await service.list_dialogs(status="escalated")

        assert len(result) == 1
        assert result[0].status == "escalated"

    async def test_get_dialog_history_dicts(
        self, service: ChatService, customer_id: UUID, dialog_id: UUID
    ):
        msgs = [
            DialogMessage(
                id=uuid4(),
                customer_id=customer_id,
                dialog_id=dialog_id,
                role="user",
                content="First",
                message_metadata=None,
            ),
            DialogMessage(
                id=uuid4(),
                customer_id=customer_id,
                dialog_id=dialog_id,
                role="assistant",
                content="Response",
                message_metadata=None,
            ),
        ]
        with patch.object(service._message_repo, "list_by_dialog", return_value=msgs):
            result = await service.get_dialog_history_dicts(dialog_id)

        assert len(result) == 2
        assert result[0] == {"role": "user", "content": "First"}
        assert result[1] == {"role": "assistant", "content": "Response"}

    async def test_get_dialog_history_dicts_respects_max_messages(
        self, service: ChatService, customer_id: UUID, dialog_id: UUID
    ):
        msgs = [
            DialogMessage(
                id=uuid4(),
                customer_id=customer_id,
                dialog_id=dialog_id,
                role="user",
                content=f"Msg {i}",
                message_metadata=None,
            )
            for i in range(10)
        ]
        with patch.object(service._message_repo, "list_by_dialog", return_value=msgs):
            result = await service.get_dialog_history_dicts(dialog_id, max_messages=3)

        assert len(result) == 3


class TestAgentReplyWithChat:
    @pytest.fixture
    def mock_agent(self, agent_id, customer_id) -> MagicMock:
        agent = MagicMock()
        agent.id = agent_id
        agent.customer_id = customer_id
        return agent

    async def test_reply_with_chat_basic_flow(
        self, mock_session, customer_id, agent_id
    ):
        lead = Lead(
            id=uuid4(),
            customer_id=customer_id,
            external_id="ext-001",
            platform="widget",
            name="Test",
        )
        dialog = Dialog(
            id=uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead.id,
            status="active",
            platform="widget",
        )
        user_msg = DialogMessage(
            id=uuid4(),
            customer_id=customer_id,
            dialog_id=dialog.id,
            role="user",
            content="Hello",
            message_metadata=None,
        )
        assistant_msg = DialogMessage(
            id=uuid4(),
            customer_id=customer_id,
            dialog_id=dialog.id,
            role="assistant",
            content="Hi there!",
            message_metadata={"confidence": 0.95},
        )

        chat_service = ChatService(mock_session, customer_id)
        agent_service = AgentService(
            mock_session, customer_id, chat_service=chat_service
        )

        with (
            patch.object(
                chat_service._lead_repo, "get_by_external_id", return_value=None
            ),
            patch.object(chat_service._lead_repo, "create", return_value=lead),
            patch.object(
                chat_service._dialog_repo, "get_active_dialog", return_value=None
            ),
            patch.object(chat_service._dialog_repo, "create", return_value=dialog),
            patch.object(
                chat_service._message_repo,
                "create",
                side_effect=[user_msg, assistant_msg],
            ),
            patch.object(chat_service._message_repo, "list_by_dialog", return_value=[]),
            patch.object(
                agent_service,
                "reply",
                return_value=AgentReplyResponse(
                    answer="Hi there!",
                    used_chunks=[],
                    confidence=0.95,
                    intent="greeting",
                    need_escalation=False,
                    suggested_order_items=[],
                ),
            ),
            patch.object(
                chat_service._dialog_repo,
                "escalate_dialog",
                wraps=chat_service._dialog_repo.escalate_dialog,
            ),
        ):
            result = await agent_service.reply_with_chat(
                agent_id=agent_id,
                message="Hello",
                lead_external_id="ext-001",
                platform="widget",
                lead_name="Test",
            )

        assert result.answer == "Hi there!"
        assert result.confidence == 0.95
        assert result.need_escalation is False
        assert mock_session.commit.called

    async def test_reply_with_chat_escalation(
        self, mock_session, customer_id, agent_id
    ):
        from uuid import uuid4 as _uuid4

        lead = Lead(
            id=_uuid4(),
            customer_id=customer_id,
            external_id="ext-002",
            platform="widget",
            name="Test",
        )
        dialog = Dialog(
            id=_uuid4(),
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead.id,
            status="active",
            platform="widget",
        )
        escalated_dialog = Dialog(
            id=dialog.id,
            customer_id=customer_id,
            agent_id=agent_id,
            lead_id=lead.id,
            status="escalated",
            platform="widget",
        )
        user_msg = DialogMessage(
            id=_uuid4(),
            customer_id=customer_id,
            dialog_id=dialog.id,
            role="user",
            content="Talk to manager",
            message_metadata=None,
        )
        assistant_msg = DialogMessage(
            id=_uuid4(),
            customer_id=customer_id,
            dialog_id=dialog.id,
            role="assistant",
            content="Connecting...",
            message_metadata={
                "need_escalation": True,
                "confidence": 0.5,
            },
        )

        chat_service = ChatService(mock_session, customer_id)
        agent_service = AgentService(
            mock_session, customer_id, chat_service=chat_service
        )

        mock_escalation = MagicMock()
        mock_escalation.id = _uuid4()

        with (
            patch.object(
                chat_service._lead_repo, "get_by_external_id", return_value=None
            ),
            patch.object(chat_service._lead_repo, "create", return_value=lead),
            patch.object(
                chat_service._dialog_repo, "get_active_dialog", return_value=None
            ),
            patch.object(chat_service._dialog_repo, "create", return_value=dialog),
            patch.object(
                chat_service._message_repo,
                "create",
                side_effect=[user_msg, assistant_msg],
            ),
            patch.object(chat_service._message_repo, "list_by_dialog", return_value=[]),
            patch.object(
                chat_service._dialog_repo,
                "escalate_dialog",
                return_value=escalated_dialog,
            ),
            patch.object(
                agent_service,
                "reply",
                return_value=AgentReplyResponse(
                    answer="Connecting...",
                    used_chunks=[],
                    confidence=0.5,
                    intent="escalation",
                    need_escalation=True,
                    suggested_order_items=[],
                ),
            ),
            patch(
                "app.services.agent.EscalationService.create_escalation",
                return_value=mock_escalation,
            ),
            patch(
                "app.services.agent.EscalationService.schedule_notifications",
                return_value=None,
            ),
        ):
            result = await agent_service.reply_with_chat(
                agent_id=agent_id,
                message="Talk to manager",
                lead_external_id="ext-002",
                platform="widget",
            )

        assert result.need_escalation is True
        assert mock_session.commit.called

    async def test_reply_with_chat_raises_without_chat_service(
        self, mock_session, customer_id, agent_id
    ):
        agent_service = AgentService(mock_session, customer_id, chat_service=None)

        with pytest.raises(RuntimeError, match="ChatService not provided"):
            await agent_service.reply_with_chat(
                agent_id=agent_id,
                message="test",
                lead_external_id="ext-001",
                platform="widget",
            )
