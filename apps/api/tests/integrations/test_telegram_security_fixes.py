"""Интеграционные регрессии security-хардненинга Telegram."""

from __future__ import annotations

from typing import Optional, cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app.api.v1.routers.telegram import telegram_webhook
from app.core.config import settings
from app.core.crypto import encrypt_value
from app.core.encrypted_column import (
    ENCRYPTED_TEXT_PREFIX,
    decrypt_text_at_rest,
)
from app.core.rate_limit import webhook_rate_limiter
from app.models.orders import EscalationEvent, NotificationLog, NotificationTarget
from app.models.phase2 import Agent, CustomerAccount, User
from app.models.telegram import (
    TelegramBotConfig,
    TelegramManagerEscalationSelection,
    TelegramProcessedUpdate,
    TelegramWebhookRemoval,
)
from app.schemas.telegram import (
    TelegramCallbackMessage,
    TelegramCallbackQuery,
    TelegramChat,
    TelegramMessage,
    TelegramUpdate,
    TelegramUser,
)
from app.services.chat import ChatService
from app.services.escalation import EscalationService
from app.services.telegram_connection import (
    TelegramConnectionService,
    retry_pending_webhook_removals,
)
from app.services.telegram_updates import encode_update_response_text
from app.tasks.notifications import _send_telegram_notification
from tests.integrations.telegram_fake import (
    BOT_A,
    TOKEN_A,
    TOKEN_B,
    FakeTelegram,
    expected_webhook_url,
    install_fake_telegram,
)

pytestmark = pytest.mark.integration

MANAGER_TG_ID = 900001
MANAGER_CHAT_ID = 900002
CLIENT1_CHAT = 800001
CLIENT2_CHAT = 800002


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    return install_fake_telegram(monkeypatch)


class FakeSenderExt:
    calls: list[dict] = []
    callback_answers: list[str] = []

    def __init__(self, token: str) -> None:
        self._token = token

    @classmethod
    def reset(cls) -> None:
        cls.calls = []
        cls.callback_answers = []

    async def send_message(
        self, chat_id: int, text: str, *, reply_markup: Optional[dict] = None
    ) -> bool:
        FakeSenderExt.calls.append(
            {
                "token": self._token,
                "chat_id": chat_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )
        return True

    async def answer_callback_query(
        self, callback_query_id: str, text: Optional[str] = None
    ) -> bool:
        FakeSenderExt.callback_answers.append(callback_query_id)
        return True

    async def close(self) -> None:
        pass


async def _seed(session_factory, *, with_manager: bool = False):
    async with session_factory() as session:
        tenant = CustomerAccount(id=uuid4(), name=f"Tenant {uuid4()}")
        admin = User(
            id=uuid4(),
            customer_id=tenant.id,
            email=f"a-{uuid4()}@test.com",
            password_hash="hash",
            role="admin",
            status="active",
        )
        manager = None
        if with_manager:
            manager = User(
                id=uuid4(),
                customer_id=tenant.id,
                email=f"m-{uuid4()}@test.com",
                password_hash="hash",
                role="manager",
                status="active",
                telegram_user_id=MANAGER_TG_ID,
            )
        agent = Agent(id=uuid4(), customer_id=tenant.id, name=f"Agent {uuid4()}")
        session.add_all([tenant, admin, agent])
        if manager is not None:
            session.add(manager)
        await session.commit()
        return tenant, admin, manager, agent


async def _connect(session_factory, tenant_id, agent_id, token=TOKEN_A):
    async with session_factory() as session:
        service = TelegramConnectionService(session, tenant_id)
        return await service.connect(agent_id, token)


async def _config(session_factory, agent_id) -> Optional[TelegramBotConfig]:
    async with session_factory() as session:
        result = await session.execute(
            select(TelegramBotConfig).where(TelegramBotConfig.agent_id == agent_id)
        )
        return cast(TelegramBotConfig | None, result.scalar_one_or_none())


def _payload(update_id: int, text: str = "привет", **kwargs) -> TelegramUpdate:
    msg = TelegramMessage(
        message_id=1,
        **{"from": TelegramUser(id=kwargs.get("from_id", 777), first_name="User")},
        chat=TelegramChat(id=kwargs.get("chat_id", 555), type="private"),
        date=0,
        text=text,
    )
    return TelegramUpdate(update_id=update_id, message=msg)


async def _post_webhook(
    session_factory,
    config_id,
    secret: str,
    update_id: int,
    *,
    text: str = "привет",
    from_id: int = 777,
    chat_id: int = 555,
):
    async with session_factory() as session:
        return await telegram_webhook(
            bot_id=config_id,
            payload=_payload(update_id, text=text, from_id=from_id, chat_id=chat_id),
            db=session,
            x_telegram_bot_api_secret_token=secret,
        )


class TestProcessedUpdateOwnership:
    async def test_foreign_config_processed_row_is_not_redelivered(
        self, session_factory, monkeypatch
    ):
        FakeSenderExt.reset()
        monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSenderExt)
        tenant_a, _admin_a, _manager_a, agent_a = await _seed(session_factory)
        await _connect(session_factory, tenant_a.id, agent_a.id, TOKEN_A)
        cfg_a = await _config(session_factory, agent_a.id)
        assert cfg_a is not None
        async with session_factory() as session:
            session.add(
                TelegramProcessedUpdate(
                    bot_id=cfg_a.id,
                    telegram_bot_id=BOT_A.bot_id,
                    update_id=100,
                    status="failed",
                    response_text=encode_update_response_text("Секрет A"),
                    chat_id=CLIENT1_CHAT,
                    delivery_kind="client",
                    client_chat_id=CLIENT1_CHAT,
                    claim_token=None,
                )
            )
            await session.commit()

        # A меняет бота A->B; историческая запись бота A остаётся.
        await _connect(session_factory, tenant_a.id, agent_a.id, TOKEN_B)
        # B подключает освободившегося бота A.
        tenant_b, _admin_b, _manager_b, agent_b = await _seed(session_factory)
        await _connect(session_factory, tenant_b.id, agent_b.id, TOKEN_A)
        cfg_b = await _config(session_factory, agent_b.id)
        assert cfg_b is not None and cfg_b.webhook_secret_token

        result = await _post_webhook(
            session_factory,
            cfg_b.id,
            cfg_b.webhook_secret_token,
            update_id=100,
            text="новое сообщение B",
        )
        assert result.status == "ok"
        assert FakeSenderExt.calls == []
        async with session_factory() as session:
            rows_b = (
                (
                    await session.execute(
                        select(TelegramProcessedUpdate).where(
                            TelegramProcessedUpdate.bot_id == cfg_b.id,
                            TelegramProcessedUpdate.update_id == 100,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert rows_b == []
            old = (
                await session.execute(
                    select(TelegramProcessedUpdate).where(
                        TelegramProcessedUpdate.bot_id == cfg_a.id,
                        TelegramProcessedUpdate.update_id == 100,
                    )
                )
            ).scalar_one()
            assert old.status == "failed"


class TestWebhookHardening:
    async def test_non_ascii_secret_header_returns_403_not_500(self, session_factory):
        tenant, _admin, _manager, agent = await _seed(session_factory)
        await _connect(session_factory, tenant.id, agent.id)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None
        async with session_factory() as session:
            with pytest.raises(HTTPException) as exc:
                await telegram_webhook(
                    bot_id=cfg.id,
                    payload=_payload(1),
                    db=session,
                    x_telegram_bot_api_secret_token="ÿþ",
                )
        assert exc.value.status_code == 403

    async def test_webhook_secrets_are_encrypted_at_rest(self, session_factory):
        tenant, _admin, _manager, agent = await _seed(session_factory)
        await _connect(session_factory, tenant.id, agent.id)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None and cfg.webhook_secret_token
        secret = cfg.webhook_secret_token
        async with session_factory() as session:
            row = await session.get(TelegramBotConfig, cfg.id)
            assert row is not None
            row.pending_webhook_secret_token = "pending-plain-secret"
            await session.commit()
        async with session_factory() as session:
            raw = (
                await session.execute(
                    text(
                        "SELECT webhook_secret_token, pending_webhook_secret_token "
                        "FROM telegram_bot_config WHERE id = :id"
                    ),
                    {"id": cfg.id},
                )
            ).one()
            assert raw.webhook_secret_token != secret
            assert raw.webhook_secret_token.startswith(ENCRYPTED_TEXT_PREFIX)
            assert decrypt_text_at_rest(raw.webhook_secret_token) == secret
            assert raw.pending_webhook_secret_token != "pending-plain-secret"
            assert raw.pending_webhook_secret_token.startswith(ENCRYPTED_TEXT_PREFIX)
            assert (
                decrypt_text_at_rest(raw.pending_webhook_secret_token)
                == "pending-plain-secret"
            )
        reread = await _config(session_factory, agent.id)
        assert reread is not None
        assert reread.webhook_secret_token == secret
        assert reread.pending_webhook_secret_token == "pending-plain-secret"

    async def test_per_user_rate_limit_ignores_excess_messages(self, session_factory):
        tenant, _admin, _manager, agent = await _seed(session_factory)
        await _connect(session_factory, tenant.id, agent.id)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None and cfg.webhook_secret_token
        # Заполняем окно лимита для пользователя 777.
        for _ in range(settings.TELEGRAM_USER_MESSAGES_PER_MINUTE):
            assert webhook_rate_limiter.allow(
                f"tg-user:{BOT_A.bot_id}:777", limit=999, window_seconds=60.0
            )
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=1,
            from_id=777,
        )
        assert result.status == "ignored (rate limited)"

    async def test_cleanup_job_does_not_delete_foreign_url_webhook(
        self, session_factory
    ):
        tenant, _admin, _manager, agent = await _seed(session_factory)
        await _connect(session_factory, tenant.id, agent.id, TOKEN_B)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None
        async with session_factory() as session:
            session.add(
                TelegramWebhookRemoval(
                    customer_id=tenant.id,
                    source_config_id=cfg.id,
                    bot_telegram_id=BOT_A.bot_id,
                    bot_token_encrypted=encrypt_value(TOKEN_A),
                    reason="replace",
                    attempts=1,
                )
            )
            await session.commit()
        foreign_url = expected_webhook_url(uuid4())
        FakeTelegram.webhooks[BOT_A.bot_id] = {
            "url": foreign_url,
            "secret": "foreign",
            "token": TOKEN_A,
        }
        FakeTelegram.calls = []
        async with session_factory() as session:
            processed = await retry_pending_webhook_removals(session)
        assert processed == 1
        assert ("delete_webhook", TOKEN_A) not in FakeTelegram.calls
        assert FakeTelegram.webhooks[BOT_A.bot_id]["url"] == foreign_url
        async with session_factory() as session:
            assert (
                await session.execute(select(TelegramWebhookRemoval))
            ).scalars().all() == []


class TestManagerEscalationSelection:
    async def _seed_two_escalations(self, session_factory):
        FakeSenderExt.reset()
        tenant, admin, manager, agent = await _seed(session_factory, with_manager=True)
        assert manager is not None
        await _connect(session_factory, tenant.id, agent.id)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None and cfg.webhook_secret_token
        async with session_factory() as session:
            chat = ChatService(session, tenant.id)
            esc_ids = []
            dialog_ids = []
            for idx, (client_id, client_chat) in enumerate(
                ((700001, CLIENT1_CHAT), (700002, CLIENT2_CHAT)), start=1
            ):
                lead = await chat.get_or_create_lead(
                    external_id=f"{client_id}:{client_chat}",
                    platform="telegram",
                    name=f"Client {idx}",
                )
                dialog = await chat.get_or_create_active_dialog(
                    agent_id=agent.id, lead_id=lead.id, platform="telegram"
                )
                await chat.append_message(
                    dialog_id=dialog.id, role="user", content=f"help {idx}"
                )
                esc = await EscalationService(session, tenant.id).create_escalation(
                    dialog_id=dialog.id,
                    lead_id=lead.id,
                    agent_id=agent.id,
                    reason="help",
                )
                esc_ids.append(esc.id)
                dialog_ids.append(dialog.id)
            await session.commit()
        return tenant, admin, manager, agent, cfg, esc_ids, dialog_ids

    async def test_multiple_escalations_require_inline_selection(
        self, session_factory, monkeypatch
    ):
        (
            tenant,
            _admin,
            manager,
            agent,
            cfg,
            esc_ids,
            dialog_ids,
        ) = await self._seed_two_escalations(session_factory)
        monkeypatch.setattr("app.services.telegram.TelegramClient", FakeSenderExt)

        # Без выбора при двух открытых эскалациях ответ не уходит клиентам.
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=200,
            text="ответ менеджера",
            from_id=MANAGER_TG_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        assert all(c["chat_id"] == MANAGER_CHAT_ID for c in FakeSenderExt.calls)
        assert any("несколько эскалаций" in c["text"] for c in FakeSenderExt.calls)
        async with session_factory() as session:
            for esc_id in esc_ids:
                esc = await session.get(EscalationEvent, esc_id)
                assert esc is not None and esc.status == "open"

        # Нажатие inline-кнопки выбирает первую эскалацию.
        FakeSenderExt.calls = []
        callback_payload = TelegramUpdate(
            update_id=201,
            callback_query=TelegramCallbackQuery(
                id="cb-1",
                **{"from": TelegramUser(id=MANAGER_TG_ID, first_name="Manager")},
                message=TelegramCallbackMessage(
                    message_id=10,
                    chat=TelegramChat(id=MANAGER_CHAT_ID, type="private"),
                ),
                data=f"esc:{esc_ids[0]}",
            ),
        )
        async with session_factory() as session:
            callback_result = await telegram_webhook(
                bot_id=cfg.id,
                payload=callback_payload,
                db=session,
                x_telegram_bot_api_secret_token=cfg.webhook_secret_token,
            )
        assert callback_result.status == "ok"
        assert FakeSenderExt.callback_answers == ["cb-1"]
        assert any("Эскалация выбрана" in c["text"] for c in FakeSenderExt.calls)
        async with session_factory() as session:
            selection = (
                await session.execute(select(TelegramManagerEscalationSelection))
            ).scalar_one()
            assert selection.escalation_id == esc_ids[0]
            assert selection.bot_config_id == cfg.id
            assert selection.manager_user_id == manager.id

        # Следующий текст менеджера уходит выбранному клиенту.
        FakeSenderExt.calls = []
        result = await _post_webhook(
            session_factory,
            cfg.id,
            cfg.webhook_secret_token,
            update_id=202,
            text="ответ для первого",
            from_id=MANAGER_TG_ID,
            chat_id=MANAGER_CHAT_ID,
        )
        assert result.status == "ok"
        client_sends = [
            c
            for c in FakeSenderExt.calls
            if c["chat_id"] in (CLIENT1_CHAT, CLIENT2_CHAT)
        ]
        assert len(client_sends) == 1
        assert client_sends[0]["chat_id"] == CLIENT1_CHAT
        assert "ответ для первого" in client_sends[0]["text"]
        async with session_factory() as session:
            esc1 = await session.get(EscalationEvent, esc_ids[0])
            esc2 = await session.get(EscalationEvent, esc_ids[1])
            assert esc1 is not None and esc1.status == "resolved"
            assert esc2 is not None and esc2.status == "open"
            selections = (
                (await session.execute(select(TelegramManagerEscalationSelection)))
                .scalars()
                .all()
            )
            assert selections == []

    async def test_telegram_notification_contains_inline_selection_button(
        self, session_factory, monkeypatch
    ):
        FakeSenderExt.reset()
        monkeypatch.setattr("app.tasks.notifications.TelegramClient", FakeSenderExt)
        tenant, _admin, manager, agent = await _seed(session_factory, with_manager=True)
        assert manager is not None
        await _connect(session_factory, tenant.id, agent.id)
        cfg = await _config(session_factory, agent.id)
        assert cfg is not None
        async with session_factory() as session:
            session.add(
                NotificationTarget(
                    customer_id=tenant.id,
                    user_id=manager.id,
                    notification_type="telegram",
                    target_value=str(MANAGER_TG_ID),
                    is_active=True,
                )
            )
            await session.commit()
            chat = ChatService(session, tenant.id)
            lead = await chat.get_or_create_lead(
                external_id=f"700001:{CLIENT1_CHAT}",
                platform="telegram",
                name="Client",
            )
            dialog = await chat.get_or_create_active_dialog(
                agent_id=agent.id, lead_id=lead.id, platform="telegram"
            )
            await chat.append_message(dialog_id=dialog.id, role="user", content="help")
            escalation = await EscalationService(session, tenant.id).create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
                reason="help",
            )
            await session.commit()
            log = (
                await session.execute(
                    select(NotificationLog).where(
                        NotificationLog.escalation_event_id == escalation.id
                    )
                )
            ).scalar_one()
            ok, error = await _send_telegram_notification(session, log)
        assert ok is True and error is None
        assert len(FakeSenderExt.calls) == 1
        call = FakeSenderExt.calls[0]
        assert call["chat_id"] == MANAGER_TG_ID
        assert call["text"] == log.body
        keyboard = call["reply_markup"]["inline_keyboard"]
        assert keyboard[0][0]["callback_data"] == f"esc:{escalation.id}"
