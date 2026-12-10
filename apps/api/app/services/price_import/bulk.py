"""Массовая запись прайса: INSERT ... ON CONFLICT DO UPDATE пачками.

Вместо «SELECT + INSERT/UPDATE + COMMIT» на каждую строку (так работал старый
импорт: несколько round-trip'ов и commit на строку) — один многострочный
statement на пачку из ``chunk_size`` строк. Всё выполняется в транзакции
вызывающего: commit/rollback делает он, поэтому импорт атомарен.

Бизнес-ключи (tenant-aware):
- товар: (customer_id, sku)   — uq_product_customer_sku;
- услуга: (customer_id, name) — uq_service_customer_name;
- цена: product_id / service_id — частичные уникальные индексы
  uq_price_item_product / uq_price_item_service.

Повторный запуск того же файла даёт то же состояние БД (идемпотентность по
бизнес-ключу): существующие записи обновляются теми же значениями.
Внутри файла ключи уникальны (проверяет валидатор) — иначе PostgreSQL
отказал бы с «ON CONFLICT DO UPDATE command cannot affect row a second time».
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Optional, TypeVar
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pricing import PriceItem, Product, Service
from app.services.price_import.parser import (
    ROW_TYPE_PRODUCT,
    ROW_TYPE_SERVICE,
    ValidRow,
)

T = TypeVar("T")

# Выборка существующих ключей для preview: IN-список ограничиваем, чтобы не
# упереться в лимит параметров asyncpg (32767).
_LOOKUP_CHUNK = 5000


def chunked(items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    size = max(1, size)
    for start in range(0, len(items), size):
        yield items[start : start + size]


async def count_existing(
    session: AsyncSession, customer_id: UUID, rows: Sequence[ValidRow]
) -> tuple[int, int]:
    """Сколько валидных строк создадут новые записи и сколько обновят имеющиеся.

    Только SELECT: на preview прайс не меняется.
    """
    skus = [r.key for r in rows if r.type == ROW_TYPE_PRODUCT]
    names = [r.key for r in rows if r.type == ROW_TYPE_SERVICE]

    existing = 0
    for chunk in chunked(skus, _LOOKUP_CHUNK):
        existing += (
            await session.scalar(
                select(func.count())
                .select_from(Product)
                .where(Product.customer_id == customer_id, Product.sku.in_(chunk))
            )
            or 0
        )
    for chunk in chunked(names, _LOOKUP_CHUNK):
        existing += (
            await session.scalar(
                select(func.count())
                .select_from(Service)
                .where(Service.customer_id == customer_id, Service.name.in_(chunk))
            )
            or 0
        )

    return len(rows) - existing, existing


async def upsert_products(
    session: AsyncSession,
    customer_id: UUID,
    rows: Sequence[ValidRow],
    *,
    chunk_size: int,
) -> dict[str, UUID]:
    """Upsert товаров по (customer_id, sku). Возвращает sku -> product.id."""
    ids: dict[str, UUID] = {}
    ordered = sorted(rows, key=lambda r: r.key)  # единый порядок блокировок
    for chunk in chunked(ordered, chunk_size):
        stmt = pg_insert(Product).values(
            [
                {
                    "id": uuid4(),
                    "customer_id": customer_id,
                    "sku": r.sku,
                    "name": r.name,
                    "description": r.description,
                    "category": r.category,
                    "unit": r.unit,
                }
                for r in chunk
            ]
        )
        upsert = stmt.on_conflict_do_update(
            constraint="uq_product_customer_sku",
            set_={
                "name": stmt.excluded.name,
                "description": stmt.excluded.description,
                "category": stmt.excluded.category,
                "unit": stmt.excluded.unit,
                "updated_at": func.now(),
            },
        ).returning(Product.sku, Product.id)
        result = await session.execute(upsert)
        ids.update({sku: pid for sku, pid in result.all()})
    return ids


async def upsert_services(
    session: AsyncSession,
    customer_id: UUID,
    rows: Sequence[ValidRow],
    *,
    chunk_size: int,
) -> dict[str, UUID]:
    """Upsert услуг по (customer_id, name). Возвращает name -> service.id."""
    ids: dict[str, UUID] = {}
    ordered = sorted(rows, key=lambda r: r.key)
    for chunk in chunked(ordered, chunk_size):
        stmt = pg_insert(Service).values(
            [
                {
                    "id": uuid4(),
                    "customer_id": customer_id,
                    "name": r.name,
                    "description": r.description,
                    "category": r.category,
                    "duration_minutes": r.duration_minutes,
                }
                for r in chunk
            ]
        )
        upsert = stmt.on_conflict_do_update(
            constraint="uq_service_customer_name",
            set_={
                "description": stmt.excluded.description,
                "category": stmt.excluded.category,
                "duration_minutes": stmt.excluded.duration_minutes,
                "updated_at": func.now(),
            },
        ).returning(Service.name, Service.id)
        result = await session.execute(upsert)
        ids.update({name: sid for name, sid in result.all()})
    return ids


async def upsert_prices(
    session: AsyncSession,
    customer_id: UUID,
    entries: Sequence[tuple[Optional[UUID], Optional[UUID], ValidRow]],
    *,
    chunk_size: int,
) -> None:
    """Upsert цен. ``entries`` — (product_id, service_id, строка); ровно один из
    id задан (его требует CHECK ck_price_item_product_or_service)."""
    products = [(p, r) for p, s, r in entries if p is not None]
    services = [(s, r) for p, s, r in entries if s is not None]

    for target, items in (("product_id", products), ("service_id", services)):
        items = sorted(items, key=lambda it: str(it[0]))
        column = getattr(PriceItem, target)
        for chunk in chunked(items, chunk_size):
            stmt = pg_insert(PriceItem).values(
                [
                    {
                        "id": uuid4(),
                        "customer_id": customer_id,
                        target: owner_id,
                        "price": row.price,
                        "currency": row.currency,
                    }
                    for owner_id, row in chunk
                ]
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[column],
                index_where=column.is_not(None),
                set_={
                    "price": stmt.excluded.price,
                    "currency": stmt.excluded.currency,
                    "updated_at": func.now(),
                },
                # Страховка tenant-изоляции: чужую цену не трогаем, даже если
                # id товара каким-то образом совпал.
                where=PriceItem.customer_id == stmt.excluded.customer_id,
            )
            await session.execute(stmt)


async def bulk_import(
    session: AsyncSession,
    customer_id: UUID,
    rows: Sequence[ValidRow],
    *,
    chunk_size: int,
) -> dict[str, int]:
    """Записать все строки (товары, услуги, цены) в транзакции вызывающего.

    Не делает commit/rollback. Возвращает счётчики для результата задачи.
    """
    product_rows = [r for r in rows if r.type == ROW_TYPE_PRODUCT]
    service_rows = [r for r in rows if r.type == ROW_TYPE_SERVICE]

    product_ids = await upsert_products(
        session, customer_id, product_rows, chunk_size=chunk_size
    )
    service_ids = await upsert_services(
        session, customer_id, service_rows, chunk_size=chunk_size
    )

    entries: list[tuple[Optional[UUID], Optional[UUID], ValidRow]] = []
    for r in product_rows:
        entries.append((product_ids[r.key], None, r))
    for r in service_rows:
        entries.append((None, service_ids[r.key], r))
    await upsert_prices(session, customer_id, entries, chunk_size=chunk_size)

    return {"products": len(product_rows), "services": len(service_rows)}
