"""Маршрутизация ответов менеджера при нескольких Telegram-ботах в организации.

Регрессия: раньше выбиралась первая открытая эскалация всей организации без
фильтра по агенту, а ответ клиенту уходил через токен бота, которому пришло
сообщение менеджера. При нескольких ботах это могло закрыть чужую эскалацию
или отправить ответ не через тот бот. Также проверяем, что эскалация не
закрывается, если доставка клиенту не удалась.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.crypto import encrypt_value
from app.models.orders import EscalationEvent
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import TelegramBotConfig
from app.services.chat import ChatService
from app.services.escalation import EscalationService
from app.services.telegram import TelegramService
from tests.integrations.telegram_fake import TOKEN_A, TOKEN_B, BOT_A, BOT_B

pytestmark = pytest.mark.integration

MANAGER_TELEGRAM_ID = 900001
MANAGER_CHAT_ID = 900002
CLIENT_A_ID, CLIENT_A_CHAT = 700001, 800001
CLIENT_B_ID, CLIENT_B_CHAT = 700002, 800002


class FakeSender:
    instances: list["FakeSender"] = []
    sends: list[tuple[str, int, str]] = []
    fail_chats: set[int] = set()

    def __init__(self, token: str) -> None:
        self.token = token
        FakeSender.instances.append(self)

    async def send_message(self, chat_id: int, text: str) -> bool:
        FakeSender.sends.append((self.token, chat_id, text))
        if chat_id in FakeSender.fail_chats:
            return False
        return True

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def fake_sender(monkeypatch):
    FakeSender.instances = []
    FakeSender.sends = []
    FakeSender.fail_chats = set()
    monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSender)
    return FakeSender


async def _seed_two_bots(session_factory):
    async with session_factory() as session:
        tenant = CustomerAccount(id=uuid4(), name=f"Org {uuid4()}")
        manager = User(
            id=uuid4(),
            customer_id=tenant.id,
            email=f"manager-{uuid4()}@test.com",
            password_hash="hash",
            role="manager",
            status="active",
            telegram_user_id=MANAGER_TELEGRAM_ID,
        )
        session.add_all([tenant, manager])
        await session.flush()
        agent_a = Agent(id=uuid4(), customer_id=tenant.id, name="Agent A")
        agent_b = Agent(id=uuid4(), customer_id=tenant.id, name="Agent B")
        session.add_all([agent_a, agent_b])
        await session.flush()
        cfg_a = TelegramBotConfig(
            customer_id=tenant.id,
            agent_id=agent_a.id,
            bot_token_encrypted=encrypt_value(TOKEN_A),
            bot_telegram_id=BOT_A.bot_id,
            bot_username=BOT_A.username,
            bot_first_name=BOT_A.first_name,
            webhook_secret_token="secret-a",
            webhook_status="configured",
            is_active=True,
        )
        cfg_b = TelegramBotConfig(
            customer_id=tenant.id,
            agent_id=agent_b.id,
            bot_token_encrypted=encrypt_value(TOKEN_B),
            bot_telegram_id=BOT_B.bot_id,
            bot_username=BOT_B.username,
            bot_first_name=BOT_B.first_name,
            webhook_secret_token="secret-b",
            webhook_status="configured",
            is_active=True,
        )
        session.add_all([cfg_a, cfg_b])
        await session.commit()
        await session.refresh(manager)
        await session.refresh(agent_a)
        await session.refresh(agent_b)
        await session.refresh(cfg_a)
        await session.refresh(cfg_b)
        return tenant, manager, agent_a, agent_b, cfg_a, cfg_b


async def _create_escalation(session, tenant_id, agent_id, lead_external_id, text):
    chat = ChatService(session, tenant_id)
    lead = await chat.get_or_create_lead(
        external_id=lead_external_id, platform="telegram", name="Client"
    )
    dialog = await chat.get_or_create_active_dialog(
        agent_id=agent_id, lead_id=lead.id, platform="telegram"
    )
    await chat.append_message(dialog_id=dialog.id, role="user", content=text)
    escalation = await EscalationService(session, tenant_id).create_escalation(
        dialog_id=dialog.id, lead_id=lead.id, agent_id=agent_id, reason="help"
    )
    await session.commit()
    return escalation


class TestMultiBotManagerRouting:
    async def test_manager_reply_handles_only_escalation_of_receiving_bot_agent(
        self, session_factory, fake_sender
    ):
        async with session_factory() as session:
            (
                tenant,
                manager,
                agent_a,
                agent_b,
                cfg_a,
                cfg_b,
            ) = await _seed_two_bots(session_factory)
            esc_a = await _create_escalation(
                session,
                tenant.id,
                agent_a.id,
                f"{CLIENT_A_ID}:{CLIENT_A_CHAT}",
                "Нужен менеджер A",
            )
            esc_b = await _create_escalation(
                session,
                tenant.id,
                agent_b.id,
                f"{CLIENT_B_ID}:{CLIENT_B_CHAT}",
                "Нужен менеджер B",
            )
            esc_a_id, esc_b_id = esc_a.id, esc_b.id
            manager_id = manager.id

            # Менеджер отвечает через бота B.
            await TelegramService(session).handle_webhook(
                bot_config=cfg_b,
                chat_id=MANAGER_CHAT_ID,
                text="Ответ для клиента B",
                from_id=MANAGER_TELEGRAM_ID,
                from_name="Manager",
                bot_token=TOKEN_B,
            )

        async with session_factory() as session:
            esc_a_after = await session.get(EscalationEvent, esc_a_id)
            esc_b_after = await session.get(EscalationEvent, esc_b_id)
            assert esc_a_after is not None and esc_a_after.status == "open"
            assert esc_b_after is not None and esc_b_after.status == "resolved"
            assert esc_b_after.resolved_by_user_id == manager_id

        # Ответ клиенту B ушёл через токен бота B; клиенту A ничего не ушло.
        sends = fake_sender.sends
        assert any(
            token == TOKEN_B
            and chat_id == CLIENT_B_CHAT
            and "Ответ для клиента B" in text
            for token, chat_id, text in sends
        )
        assert not any(chat_id == CLIENT_A_CHAT for _, chat_id, _ in sends)
        assert not any(token == TOKEN_A for token, _, _ in sends)

    async def test_manager_reply_via_wrong_bot_does_not_touch_other_agent_escalation(
        self, session_factory, fake_sender
    ):
        async with session_factory() as session:
            (
                tenant,
                _manager,
                agent_a,
                _agent_b,
                _cfg_a,
                cfg_b,
            ) = await _seed_two_bots(session_factory)
            esc_a = await _create_escalation(
                session,
                tenant.id,
                agent_a.id,
                f"{CLIENT_A_ID}:{CLIENT_A_CHAT}",
                "Нужен менеджер A",
            )
            esc_a_id = esc_a.id

            await TelegramService(session).handle_webhook(
                bot_config=cfg_b,
                chat_id=MANAGER_CHAT_ID,
                text="Случайный ответ не тому боту",
                from_id=MANAGER_TELEGRAM_ID,
                from_name="Manager",
                bot_token=TOKEN_B,
            )

        async with session_factory() as session:
            esc_a_after = await session.get(EscalationEvent, esc_a_id)
            assert esc_a_after is not None and esc_a_after.status == "open"

        sends = fake_sender.sends
        # Сообщение ушло только менеджеру в его чат, но не клиенту A.
        assert not any(chat_id == CLIENT_A_CHAT for _, chat_id, _ in sends)
        assert any(
            token == TOKEN_B
            and chat_id == MANAGER_CHAT_ID
            and "Нет активных эскалаций" in text
            for token, chat_id, text in sends
        )

    async def test_delivery_failure_does_not_resolve_escalation(
        self, session_factory, fake_sender
    ):
        fake_sender.fail_chats.add(CLIENT_B_CHAT)
        async with session_factory() as session:
            (
                tenant,
                _manager,
                _agent_a,
                agent_b,
                _cfg_a,
                cfg_b,
            ) = await _seed_two_bots(session_factory)
            esc_b = await _create_escalation(
                session,
                tenant.id,
                agent_b.id,
                f"{CLIENT_B_ID}:{CLIENT_B_CHAT}",
                "Нужен менеджер B",
            )
            esc_b_id = esc_b.id
            await TelegramService(session).handle_webhook(
                bot_config=cfg_b,
                chat_id=MANAGER_CHAT_ID,
                text="Ответ не доставится",
                from_id=MANAGER_TELEGRAM_ID,
                from_name="Manager",
                bot_token=TOKEN_B,
            )
        async with session_factory() as session:
            esc_b_after = await session.get(EscalationEvent, esc_b_id)
            assert esc_b_after is not None and esc_b_after.status == "open"

        sends = fake_sender.sends
        assert any(chat_id == CLIENT_B_CHAT for _, chat_id, _ in sends)
        assert any(
            chat_id == MANAGER_CHAT_ID and "Не удалось отправить ответ клиенту" in text
            for _, chat_id, text in sends
        )
        assert not any(
            chat_id == MANAGER_CHAT_ID and "Ответ отправлен клиенту" in text
            for _, chat_id, text in sends
        )

    async def test_manager_reply_for_widget_escalation_keeps_it_open_and_history_clean(
        self, session_factory, fake_sender
    ):
        async with session_factory() as session:
            (
                tenant,
                _manager,
                agent_a,
                _agent_b,
                cfg_a,
                _cfg_b,
            ) = await _seed_two_bots(session_factory)
            chat = ChatService(session, tenant.id)
            lead = await chat.get_or_create_lead(
                external_id="visitor-1", platform="widget", name="Widget Client"
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent_a.id,
                lead_id=lead.id,
                platform="widget",
            )
            await chat.append_message(
                dialog_id=dialog.id, role="user", content="Нужен менеджер"
            )
            escalation = await EscalationService(session, tenant.id).create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent_a.id,
                reason="help",
            )
            await session.commit()
            escalation_id, dialog_id = escalation.id, dialog.id

            await TelegramService(session).handle_webhook(
                bot_config=cfg_a,
                chat_id=MANAGER_CHAT_ID,
                text="Ответ через Telegram",
                from_id=MANAGER_TELEGRAM_ID,
                from_name="Manager",
                bot_token=TOKEN_A,
            )

        async with session_factory() as session:
            escalation_after = await session.get(EscalationEvent, escalation_id)
            assert escalation_after is not None
            assert escalation_after.status == "open"
            messages = await ChatService(session, tenant.id).get_dialog_messages(
                dialog_id
            )
            assert [m.role for m in messages] == ["user"]
            assert all("Ответ через Telegram" not in m.content for m in messages)

        sends = fake_sender.sends
        assert any(
            chat_id == MANAGER_CHAT_ID
            and "невозможна" in text
            and "Эскалация осталась открытой" in text
            for _, chat_id, text in sends
        )
        assert not any(
            chat_id == MANAGER_CHAT_ID and "Ответ отправлен клиенту" in text
            for _, chat_id, text in sends
        )
        # Клиенту widget-канала через Telegram ничего не отправлялось.
        assert not any(chat_id != MANAGER_CHAT_ID for _, chat_id, _ in sends)
