"""Межпроцессная сериализация операций с Telegram-подключениями.

Locks берутся через PostgreSQL advisory locks на отдельном соединении,
которое удерживается открытым на время операции. Это работает одинаково для
нескольких backend-инстансов и не зависит от Redis. Бизнес-транзакция при этом
остаётся короткой: intent/результат коммитятся отдельными транзакциями, а
внешние вызовы Telegram выполняются без открытой бизнес-транзакции.

Все ключи locks сортируются перед захватом (единый глобальный порядок), чтобы
операции с парой «старый бот + новый бот» не могли взаимно заблокироваться.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

_HELD_KEYS: ContextVar[frozenset[int]] = ContextVar(
    "telegram_connection_held_lock_keys", default=frozenset()
)
_NAMESPACE = "telegram-connection-locks"


def _lock_key(name: str) -> int:
    digest = hashlib.sha256(f"{_NAMESPACE}:{name}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def agent_lock_name(agent_id: Any) -> str:
    return f"agent:{agent_id}"


def bot_lock_name(bot_telegram_id: int) -> str:
    return f"bot:{bot_telegram_id}"


def customer_lock_name(customer_id: Any) -> str:
    return f"customer:{customer_id}"


def _get_engine(session: AsyncSession) -> AsyncEngine:
    bind = session.bind
    if isinstance(bind, AsyncEngine):
        return bind
    if isinstance(bind, AsyncConnection):
        engine = bind.engine
        if isinstance(engine, AsyncEngine):
            return engine
    raise RuntimeError("Telegram operation lock requires an async SQLAlchemy engine")


@asynccontextmanager
async def acquire_telegram_locks(
    session: AsyncSession, *names: str
) -> AsyncIterator[None]:
    """Захватить advisory locks по именам (None/пустые имена игнорируются).

    Вложенный вызов с уже удерживаемыми ключами не открывает второе
    соединение. Новые ключи во вложенном вызове запрещены: это защищает от
    случайного нарушения порядка захвата и дедлайнов.
    """
    wanted = sorted({_lock_key(name) for name in names if name})
    if not wanted:
        yield
        return

    held = _HELD_KEYS.get()
    missing = [key for key in wanted if key not in held]
    if not missing:
        yield
        return
    if held:
        raise RuntimeError(
            "Nested telegram lock acquisition with new keys is not allowed"
        )

    engine = _get_engine(session)
    token = _HELD_KEYS.set(frozenset(wanted))
    try:
        async with engine.connect() as lock_conn:
            async with lock_conn.begin():
                for key in wanted:
                    await lock_conn.execute(
                        text("SELECT pg_advisory_xact_lock(:key)"), {"key": key}
                    )
                yield
    finally:
        _HELD_KEYS.reset(token)


def collect_lock_names(
    *,
    customer_id: Any = None,
    agent_id: Any = None,
    bot_ids: Iterable[int | None] = (),
) -> list[str]:
    names: list[str] = []
    if customer_id is not None:
        names.append(customer_lock_name(customer_id))
    if agent_id is not None:
        names.append(agent_lock_name(agent_id))
    for bot_id in bot_ids:
        if isinstance(bot_id, int) and not isinstance(bot_id, bool) and bot_id > 0:
            names.append(bot_lock_name(bot_id))
    return names
