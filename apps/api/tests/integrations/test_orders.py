"""Интеграционные тесты для заказов, эскалаций и уведомлений."""

from uuid import uuid4
from decimal import Decimal

import pytest

from app.models.phase2 import CustomerAccount, Agent, User
from app.models.chat import Lead, Dialog
from app.models.pricing import Product, PriceItem
from app.repositories.orders import (
    PreliminaryOrderRepository,
    EscalationEventRepository,
    NotificationTargetRepository,
    NotificationLogRepository,
)
from app.services.orders import OrderService
from app.services.escalation import EscalationService
from app.schemas.orders import PreliminaryOrderCreate, OrderItemCreate


@pytest.fixture
async def customer(session_factory):
    async with session_factory() as session:
        c = CustomerAccount(name=f"Test Customer {uuid4().hex[:8]}")
        session.add(c)
        await session.commit()
        await session.refresh(c)
        return c


@pytest.fixture
async def agent(session_factory, customer):
    async with session_factory() as session:
        a = Agent(
            customer_id=customer.id,
            name=f"Test Agent {uuid4().hex[:8]}",
        )
        session.add(a)
        await session.commit()
        await session.refresh(a)
        return a


@pytest.fixture
async def lead(session_factory, customer):
    async with session_factory() as session:
        lead_obj = Lead(
            customer_id=customer.id,
            external_id=f"ext_{uuid4().hex[:8]}",
            platform="test",
        )
        session.add(lead_obj)
        await session.commit()
        await session.refresh(lead_obj)
        return lead_obj


@pytest.fixture
async def dialog(session_factory, customer, agent, lead):
    async with session_factory() as session:
        d = Dialog(
            customer_id=customer.id,
            agent_id=agent.id,
            lead_id=lead.id,
            status="active",
            platform="test",
        )
        session.add(d)
        await session.commit()
        await session.refresh(d)
        return d


@pytest.fixture
async def product_with_price(session_factory, customer):
    async with session_factory() as session:
        product = Product(
            customer_id=customer.id,
            sku=f"SKU-{uuid4().hex[:8].upper()}",
            name="Test Product",
            unit="pcs",
        )
        session.add(product)
        await session.commit()
        await session.refresh(product)

        price = PriceItem(
            customer_id=customer.id,
            product_id=product.id,
            price=199.99,
            currency="RUB",
        )
        session.add(price)
        await session.commit()
        await session.refresh(product)
        await session.refresh(price)

        return product


@pytest.fixture
async def manager_user(session_factory, customer):
    async with session_factory() as session:
        u = User(
            customer_id=customer.id,
            email=f"manager_{uuid4().hex[:8]}@test.com",
            password_hash="hash",
            role="manager",
        )
        session.add(u)
        await session.commit()
        await session.refresh(u)
        return u


@pytest.mark.integration
class TestOrderService:
    async def test_create_preliminary_order(
        self, session_factory, customer, agent, lead, dialog, product_with_price
    ):
        async with session_factory() as session:
            service = OrderService(session, customer.id)
            items = [
                OrderItemCreate(
                    item_type="product",
                    product_id=product_with_price.id,
                    item_name=product_with_price.name,
                    sku=product_with_price.sku,
                    quantity=2,
                    unit_price=Decimal("199.99"),
                    total_price=Decimal("399.98"),
                )
            ]
            order_data = PreliminaryOrderCreate(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
                items=items,
                total_amount=Decimal("399.98"),
                notes="Test order",
            )
            order = await service.create_preliminary_order(order_data)

            assert order.id is not None
            assert order.status == "draft"
            assert order.customer_id == customer.id
            assert order.dialog_id == dialog.id
            assert float(order.total_amount) == 399.98

    async def test_confirm_order(
        self,
        session_factory,
        customer,
        agent,
        lead,
        dialog,
        product_with_price,
        manager_user,
    ):
        async with session_factory() as session:
            order_repo = PreliminaryOrderRepository(session, customer.id)
            order = await order_repo.create(
                {
                    "customer_id": customer.id,
                    "dialog_id": dialog.id,
                    "lead_id": lead.id,
                    "agent_id": agent.id,
                    "status": "draft",
                    "total_amount": 399.98,
                }
            )

            service = OrderService(session, customer.id)
            confirmed = await service.confirm_order(order.id, manager_user.id)

            assert confirmed is not None
            assert confirmed.status == "confirmed"
            assert confirmed.confirmed_by_user_id == manager_user.id
            assert confirmed.confirmed_at is not None

    async def test_list_orders_by_status(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            repo = PreliminaryOrderRepository(session, customer.id)
            for i in range(3):
                await repo.create(
                    {
                        "customer_id": customer.id,
                        "dialog_id": dialog.id,
                        "lead_id": lead.id,
                        "agent_id": agent.id,
                        "status": "draft",
                        "total_amount": 100.0 * (i + 1),
                    }
                )

            service = OrderService(session, customer.id)
            orders = await service.list_orders("draft")
            assert len(orders) == 3

    async def test_list_all_orders(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            repo = PreliminaryOrderRepository(session, customer.id)
            for i in range(3):
                await repo.create(
                    {
                        "customer_id": customer.id,
                        "dialog_id": dialog.id,
                        "lead_id": lead.id,
                        "agent_id": agent.id,
                        "status": "draft" if i < 2 else "confirmed",
                        "total_amount": 100.0 * (i + 1),
                    }
                )

            service = OrderService(session, customer.id)
            orders = await service.list_orders()
            assert len(orders) == 3

    async def test_tenant_isolation_orders(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            other_customer = CustomerAccount(name=f"Other {uuid4().hex[:8]}")
            session.add(other_customer)
            await session.commit()
            await session.refresh(other_customer)

            repo = PreliminaryOrderRepository(session, customer.id)
            order = await repo.create(
                {
                    "customer_id": customer.id,
                    "dialog_id": dialog.id,
                    "lead_id": lead.id,
                    "agent_id": agent.id,
                    "status": "draft",
                    "total_amount": 100.0,
                }
            )

            other_repo = PreliminaryOrderRepository(session, other_customer.id)
            found = await other_repo.get(order.id)
            assert found is None


@pytest.mark.integration
class TestEscalationService:
    async def test_create_escalation(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            service = EscalationService(session, customer.id)
            escalation = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
                reason="Client needs manager help",
            )

            assert escalation is not None
            assert escalation.status == "open"
            assert escalation.reason == "Client needs manager help"
            assert escalation.dialog_id == dialog.id

    async def test_create_escalation_duplicate_open(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            service = EscalationService(session, customer.id)
            first = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )
            second = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )
            assert first.id == second.id

    async def test_resolve_escalation(
        self, session_factory, customer, agent, lead, dialog, manager_user
    ):
        async with session_factory() as session:
            service = EscalationService(session, customer.id)
            escalation = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )

            resolved = await service.resolve_escalation(
                escalation_id=escalation.id,
                user_id=manager_user.id,
                notes="Issue resolved",
            )
            assert resolved is not None
            assert resolved.status == "resolved"
            assert resolved.resolved_by_user_id == manager_user.id
            assert resolved.resolution_notes == "Issue resolved"

    async def test_list_escalations_by_status(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            repo = EscalationEventRepository(session, customer.id)
            for i in range(2):
                await repo.create(
                    {
                        "customer_id": customer.id,
                        "dialog_id": dialog.id,
                        "lead_id": lead.id,
                        "agent_id": agent.id,
                        "status": "open",
                        "reason": f"Reason {i}",
                    }
                )

            service = EscalationService(session, customer.id)
            escalations = await service.list_escalations("open")
            assert len(escalations) == 2

    async def test_list_all_escalations(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            repo = EscalationEventRepository(session, customer.id)
            for i in range(3):
                await repo.create(
                    {
                        "customer_id": customer.id,
                        "dialog_id": dialog.id,
                        "lead_id": lead.id,
                        "agent_id": agent.id,
                        "status": "open" if i < 2 else "resolved",
                        "reason": f"Reason {i}",
                    }
                )

            service = EscalationService(session, customer.id)
            escalations = await service.list_escalations()
            assert len(escalations) == 3

    async def test_tenant_isolation_escalations(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            other_customer = CustomerAccount(name=f"Other {uuid4().hex[:8]}")
            session.add(other_customer)
            await session.commit()
            await session.refresh(other_customer)

            repo = EscalationEventRepository(session, customer.id)
            escalation = await repo.create(
                {
                    "customer_id": customer.id,
                    "dialog_id": dialog.id,
                    "lead_id": lead.id,
                    "agent_id": agent.id,
                    "status": "open",
                }
            )

            other_repo = EscalationEventRepository(session, other_customer.id)
            found = await other_repo.get(escalation.id)
            assert found is None


@pytest.mark.integration
class TestNotificationTarget:
    async def test_create_notification_target(self, session_factory, customer):
        async with session_factory() as session:
            repo = NotificationTargetRepository(session, customer.id)
            target = await repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "email",
                    "target_value": "manager@test.com",
                }
            )

            assert target.id is not None
            assert target.notification_type == "email"
            assert target.target_value == "manager@test.com"
            assert target.is_active is True

    async def test_list_active_targets(self, session_factory, customer):
        async with session_factory() as session:
            repo = NotificationTargetRepository(session, customer.id)
            await repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "email",
                    "target_value": "active@test.com",
                }
            )
            await repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "telegram",
                    "target_value": "12345",
                    "is_active": False,
                }
            )

            active = await repo.list_active()
            assert len(active) == 1
            assert active[0].target_value == "active@test.com"


@pytest.mark.integration
class TestEscalationNotifications:
    async def test_notification_logs_created_on_escalation(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            target_repo = NotificationTargetRepository(session, customer.id)
            await target_repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "email",
                    "target_value": "manager@test.com",
                    "is_active": True,
                }
            )

            service = EscalationService(session, customer.id)
            escalation = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
                reason="Test escalation",
            )

            log_repo = NotificationLogRepository(session, customer.id)
            logs = await log_repo.list_by_escalation(escalation.id)
            assert len(logs) == 1
            assert logs[0].notification_type == "email"
            assert logs[0].target_value == "manager@test.com"
            assert logs[0].status == "pending"

    async def test_notification_log_status_update(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            target_repo = NotificationTargetRepository(session, customer.id)
            await target_repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "email",
                    "target_value": "manager@test.com",
                    "is_active": True,
                }
            )

            service = EscalationService(session, customer.id)
            escalation = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )

            log_repo = NotificationLogRepository(session, customer.id)
            logs = await log_repo.list_by_escalation(escalation.id)
            assert len(logs) == 1
            assert logs[0].status == "pending"

            updated = await log_repo.mark_sent(logs[0].id)
            assert updated is not None
            assert updated.status == "completed"
            assert updated.sent_at is not None

    async def test_notification_log_mark_failed(
        self, session_factory, customer, agent, lead, dialog
    ):
        async with session_factory() as session:
            target_repo = NotificationTargetRepository(session, customer.id)
            await target_repo.create(
                {
                    "customer_id": customer.id,
                    "notification_type": "email",
                    "target_value": "manager@test.com",
                    "is_active": True,
                }
            )

            service = EscalationService(session, customer.id)
            escalation = await service.create_escalation(
                dialog_id=dialog.id,
                lead_id=lead.id,
                agent_id=agent.id,
            )

            log_repo = NotificationLogRepository(session, customer.id)
            logs = await log_repo.list_by_escalation(escalation.id)
            assert len(logs) == 1

            updated = await log_repo.mark_failed(logs[0].id, "SMTP timeout")
            assert updated is not None
            assert updated.status == "failed"
            assert updated.error_message == "SMTP timeout"
