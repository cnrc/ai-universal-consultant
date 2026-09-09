"""Сервис для работы с предварительными заказами."""

import logging
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TaskType

from app.repositories.orders import (
    PreliminaryOrderRepository,
    OrderItemRepository,
)
from app.repositories.pricing import ProductRepository, ServiceRepository
from app.schemas.orders import (
    PreliminaryOrderCreate,
    OrderItemCreate,
)
from app.models.orders import PreliminaryOrder
from app.tasks.notifications import send_order_notification
from app.tasks.tracker import record_task_enqueued

logger = logging.getLogger(__name__)


class OrderService:
    """Сервис создания и управления предварительными заказами."""

    def __init__(self, session: AsyncSession, customer_id: UUID) -> None:
        self._session = session
        self._customer_id = customer_id
        self._order_repo = PreliminaryOrderRepository(session, customer_id)
        self._item_repo = OrderItemRepository(session, customer_id)
        self._product_repo = ProductRepository(session)
        self._service_repo = ServiceRepository(session)

    async def create_preliminary_order(
        self,
        data: PreliminaryOrderCreate,
    ) -> PreliminaryOrder:
        """
        Создать предварительный заказ на основе suggested_order_items от агента.
        Фиксирует цены на момент создания.
        """
        # Валидация и обогащение позиций заказа
        enriched_items: List[OrderItemCreate] = []
        total_amount = Decimal("0.00")

        for item in data.items:
            enriched = await self._enrich_order_item(item)
            enriched_items.append(enriched)
            total_amount += enriched.total_price

        # Создаём заказ
        order_data = {
            "customer_id": self._customer_id,
            "dialog_id": data.dialog_id,
            "lead_id": data.lead_id,
            "agent_id": data.agent_id,
            "status": "draft",
            "total_amount": float(total_amount),
            "currency": data.currency,
            "notes": data.notes,
        }
        order = await self._order_repo.create(order_data)

        # Создаём позиции заказа
        for item in enriched_items:
            item_data = {
                "customer_id": self._customer_id,
                "order_id": order.id,
                **item.model_dump(),
            }
            await self._item_repo.create(item_data)

        await self._session.flush()

        # Загружаем заказ с позициями
        order_with_items = await self._order_repo.get_with_items(order.id)
        return order_with_items  # type: ignore

    async def _enrich_order_item(
        self,
        item: OrderItemCreate,
    ) -> OrderItemCreate:
        """
        Обогатить позицию заказа: найти product/service, зафиксировать цену.
        """
        if item.item_type == "product":
            if item.product_id:
                product = await self._product_repo.get_by_id(
                    item.product_id, self._customer_id
                )
                if not product:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Product {item.product_id} not found",
                    )

                # Получить текущую цену из прайс-листа
                price_item = await self._product_repo.get_active_price(
                    item.product_id, self._customer_id
                )
                if not price_item:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No active price for product {item.product_id}",
                    )

                item.unit_price = Decimal(str(price_item.price))
                item.item_name = product.name
                item.sku = product.sku
                item.currency = price_item.currency
            else:
                # Поиск по SKU
                if not item.sku:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Either product_id or sku must be provided",
                    )

                product = await self._product_repo.get_by_sku(
                    item.sku, self._customer_id
                )
                if not product:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Product with SKU {item.sku} not found",
                    )

                price_item = await self._product_repo.get_active_price(
                    product.id, self._customer_id
                )
                if not price_item:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No active price for product {item.sku}",
                    )

                item.product_id = product.id
                item.unit_price = Decimal(str(price_item.price))
                item.item_name = product.name
                item.currency = price_item.currency

        elif item.item_type == "service":
            if item.service_id:
                service = await self._service_repo.get_by_id(
                    item.service_id, self._customer_id
                )
                if not service:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Service {item.service_id} not found",
                    )

                price_item = await self._service_repo.get_active_price(
                    item.service_id, self._customer_id
                )
                if not price_item:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No active price for service {item.service_id}",
                    )

                item.unit_price = Decimal(str(price_item.price))
                item.item_name = service.name
                item.currency = price_item.currency
            else:
                # Поиск по имени
                if not item.item_name:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Either service_id or item_name must be provided",
                    )

                service = await self._service_repo.get_by_name(
                    item.item_name, self._customer_id
                )
                if not service:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Service '{item.item_name}' not found",
                    )

                price_item = await self._service_repo.get_active_price(
                    service.id, self._customer_id
                )
                if not price_item:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"No active price for service '{item.item_name}'",
                    )

                item.service_id = service.id
                item.unit_price = Decimal(str(price_item.price))
                item.currency = price_item.currency

        # Вычислить total_price
        item.total_price = item.unit_price * Decimal(str(item.quantity))

        return item

    async def get_order(self, order_id: UUID) -> Optional[PreliminaryOrder]:
        """Получить заказ с позициями."""
        return await self._order_repo.get_with_items(order_id)

    async def list_orders(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[PreliminaryOrder]:
        """Список заказов."""
        if status:
            return await self._order_repo.list_by_status(status, skip, limit)
        return await self._order_repo.list_all(skip, limit)

    async def count_orders(self, status: Optional[str] = None) -> int:
        """Подсчитать заказы."""
        return await self._order_repo.count(status=status)

    async def confirm_order(
        self,
        order_id: UUID,
        user_id: UUID,
    ) -> Optional[PreliminaryOrder]:
        """Подтвердить заказ."""
        order = await self._order_repo.confirm_order(order_id, user_id)
        if order:
            await self._session.flush()
        return order

    async def cancel_order(self, order_id: UUID) -> Optional[PreliminaryOrder]:
        """Отменить заказ."""
        order = await self._order_repo.get(order_id)
        if not order:
            return None

        order.status = "cancelled"
        await self._session.flush()
        return order

    async def commit(self) -> None:
        """Зафиксировать транзакцию."""
        await self._session.commit()

    async def schedule_order_notification(self, order_id: UUID) -> None:
        """Поставить уведомление о заказе в очередь (best-effort, после commit)."""
        try:
            result = send_order_notification.delay(
                order_id=str(order_id), customer_id=str(self._customer_id)
            )
            await record_task_enqueued(
                result.id,
                TaskType.ORDER_NOTIFICATION,
                self._customer_id,
                resource_id=str(order_id),
            )
        except Exception:
            logger.warning(
                "Не удалось поставить уведомление о заказе в очередь", exc_info=True
            )
