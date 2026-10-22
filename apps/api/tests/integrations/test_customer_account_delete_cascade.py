"""Регрессия: DELETE /customers/{id} падал 500 на любой организации, у
которой были связанные данные (агент, прайс, диалог, сотрудник и т.д.).

Причина: почти все FK, указывающие на customer_account, стояли на
ON DELETE NO ACTION по умолчанию — а эндпоинт задуман как "удаляет
организацию и все связанные данные" (см. docstring роутера). Исправлено
миграцией 0020 (ON DELETE CASCADE на каждый такой FK, плюс один
«внучатый» случай без собственного customer_id — telegram_processed_update
через telegram_bot_config.bot_id).

Этот файл населяет организацию ОДНОЙ записью в КАЖДОЙ таблице, до которой
можно дотянуться от customer_account, и проверяет, что удаление проходит
(204) и ничего не остаётся ни в одной из них.
"""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token, hash_password
from app.models.chat import Dialog, DialogMessage, Lead
from app.models.orders import (
    EscalationEvent,
    NotificationLog,
    NotificationTarget,
    OrderItem,
    PreliminaryOrder,
)
from app.models.phase2 import (
    Agent,
    ApiKey,
    ApiKeyDomain,
    CustomerAccount,
    KnowledgeDocument,
    LlmProviderConfig,
    PromptTemplate,
    User,
    UserInvite,
)
from app.models.pricing import PriceItem, Product, Service
from app.models.tasks import BackgroundTask
from app.models.telegram import TelegramBotConfig, TelegramProcessedUpdate

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"


def _headers(user: User, tenant_id) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "customer_id": str(user.customer_id),
            "role": user.role,
        }
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_id)}


async def _table_count(session_factory: async_sessionmaker, model, where) -> int:
    async with session_factory() as session:
        result = await session.execute(
            select(func.count()).select_from(model).where(where)
        )
        return int(result.scalar_one())


class TestCustomerAccountDeleteCascade:
    async def test_delete_cascades_through_every_related_table(
        self, api_client: TestClient, session_factory: async_sessionmaker
    ):
        admin_org_id = uuid4()
        org_id = uuid4()
        now = datetime.now(timezone.utc)

        async with session_factory() as session:
            session.add(CustomerAccount(id=admin_org_id, name=f"Platform {uuid4()}"))
            session.add(CustomerAccount(id=org_id, name=f"Full Org {uuid4()}"))
            await session.flush()

            admin = User(
                id=uuid4(),
                customer_id=admin_org_id,
                email=f"admin-{uuid4().hex[:8]}@platform.io",
                password_hash=hash_password(PASSWORD),
                role="admin",
                status="active",
            )
            session.add(admin)

            manager = User(
                id=uuid4(),
                customer_id=org_id,
                email=f"manager-{uuid4().hex[:8]}@acme.io",
                password_hash=hash_password(PASSWORD),
                role="manager",
                status="active",
            )
            session.add(manager)
            await session.flush()
            session.add(
                UserInvite(
                    customer_id=org_id,
                    user_id=manager.id,
                    token_hash="0" * 64,
                    expires_at=now,
                )
            )

            provider = LlmProviderConfig(
                customer_id=org_id,
                provider_type="openai",
                model_name="gpt-4",
                api_key_encrypted=b"secret",
            )
            prompt = PromptTemplate(
                customer_id=org_id, name="Default", template_text="Hi"
            )
            session.add_all([provider, prompt])
            await session.flush()

            agent = Agent(
                customer_id=org_id,
                name="Agent 1",
                provider_config_id=provider.id,
                prompt_template_id=prompt.id,
            )
            session.add(agent)
            await session.flush()

            api_key = ApiKey(
                customer_id=org_id,
                agent_id=agent.id,
                public_id=uuid4().hex[:16],
                key_hash="hash",
                name="widget key",
            )
            session.add(api_key)
            await session.flush()
            session.add(
                ApiKeyDomain(
                    customer_id=org_id, api_key_id=api_key.id, domain_name="example.com"
                )
            )

            product = Product(customer_id=org_id, sku="SKU-1", name="Widget")
            service = Service(customer_id=org_id, name="Install")
            session.add_all([product, service])
            await session.flush()
            session.add(PriceItem(customer_id=org_id, product_id=product.id, price=10))
            session.add(PriceItem(customer_id=org_id, service_id=service.id, price=20))

            lead = Lead(customer_id=org_id, external_id="ext-1", platform="telegram")
            session.add(lead)
            await session.flush()

            dialog = Dialog(
                customer_id=org_id,
                agent_id=agent.id,
                lead_id=lead.id,
                platform="telegram",
            )
            session.add(dialog)
            await session.flush()
            session.add(
                DialogMessage(
                    customer_id=org_id, dialog_id=dialog.id, role="user", content="hi"
                )
            )

            order = PreliminaryOrder(
                customer_id=org_id,
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
                total_amount=10,
            )
            session.add(order)
            await session.flush()
            session.add(
                OrderItem(
                    customer_id=org_id,
                    order_id=order.id,
                    product_id=product.id,
                    item_type="product",
                    item_name="Widget",
                    unit_price=10,
                    total_price=10,
                )
            )

            escalation = EscalationEvent(
                customer_id=org_id,
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )
            session.add(escalation)
            await session.flush()

            target = NotificationTarget(
                customer_id=org_id,
                user_id=manager.id,
                notification_type="email",
                target_value="m@acme.io",
            )
            session.add(target)
            await session.flush()
            session.add(
                NotificationLog(
                    customer_id=org_id,
                    notification_target_id=target.id,
                    escalation_event_id=escalation.id,
                    preliminary_order_id=order.id,
                    notification_type="email",
                    target_value="m@acme.io",
                    body="hi",
                )
            )

            session.add(
                KnowledgeDocument(
                    customer_id=org_id, file_name="doc.pdf", file_path="/tmp/doc.pdf"
                )
            )
            session.add(
                BackgroundTask(id=str(uuid4()), type="import", customer_id=org_id)
            )

            bot = TelegramBotConfig(
                customer_id=org_id, agent_id=agent.id, bot_token_encrypted=b"secret"
            )
            session.add(bot)
            await session.flush()
            session.add(TelegramProcessedUpdate(bot_id=bot.id, update_id=1))

            await session.commit()
            bot_id = bot.id

        response = api_client.delete(
            f"/api/v1/customers/{org_id}", headers=_headers(admin, org_id)
        )

        assert response.status_code == 204, response.text

        # Прямые дети (своя колонка customer_id).
        direct_children = [
            Agent,
            ApiKey,
            ApiKeyDomain,
            BackgroundTask,
            Dialog,
            DialogMessage,
            EscalationEvent,
            KnowledgeDocument,
            Lead,
            LlmProviderConfig,
            NotificationLog,
            NotificationTarget,
            OrderItem,
            PreliminaryOrder,
            PriceItem,
            Product,
            PromptTemplate,
            Service,
            TelegramBotConfig,
            User,
            UserInvite,
        ]
        for model in direct_children:
            count = await _table_count(
                session_factory, model, model.customer_id == org_id  # type: ignore[attr-defined]
            )
            assert count == 0, f"{model.__tablename__} not cleaned up"

        # Единственная таблица без собственного customer_id в этой цепочке.
        processed_updates = await _table_count(
            session_factory,
            TelegramProcessedUpdate,
            TelegramProcessedUpdate.bot_id == bot_id,
        )
        assert processed_updates == 0, "telegram_processed_update not cleaned up"

        async with session_factory() as session:
            remaining_org = await session.execute(
                select(CustomerAccount).where(CustomerAccount.id == org_id)
            )
            assert remaining_org.scalar_one_or_none() is None

        # Соседняя организация (admin) и её данные не затронуты.
        async with session_factory() as session:
            survivor = await session.execute(
                select(CustomerAccount).where(CustomerAccount.id == admin_org_id)
            )
            assert survivor.scalar_one_or_none() is not None
        assert await _table_count(session_factory, User, User.id == admin.id) == 1

    async def test_delete_empty_organization_still_works(
        self, api_client: TestClient, session_factory: async_sessionmaker
    ):
        """Простой случай не должен был ломаться и раньше, но лучше
        иметь явный тест рядом с кейсом выше."""
        admin_org_id = uuid4()
        org_id = uuid4()

        async with session_factory() as session:
            session.add(CustomerAccount(id=admin_org_id, name=f"Platform {uuid4()}"))
            session.add(CustomerAccount(id=org_id, name=f"Empty Org {uuid4()}"))
            await session.flush()
            admin = User(
                id=uuid4(),
                customer_id=admin_org_id,
                email=f"admin-{uuid4().hex[:8]}@platform.io",
                password_hash=hash_password(PASSWORD),
                role="admin",
                status="active",
            )
            session.add(admin)
            await session.commit()

        response = api_client.delete(
            f"/api/v1/customers/{org_id}", headers=_headers(admin, org_id)
        )

        assert response.status_code == 204
