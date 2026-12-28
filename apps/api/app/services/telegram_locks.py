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
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

_HELD_KEYS: ContextVar[frozenset[int]] = ContextVar(
    "telegram_connection_held_lock_keys", default=frozenset()
)
_NAMESPACE = "telegram-connection-locks"


class TelegramLockTimeoutError(RuntimeError):
    """Не удалось дождаться advisory lock за отведённое время."""


def _is_lock_timeout(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if sqlstate == "57014":
        return True
    text_value = str(orig or exc).lower()
    return "statement timeout" in text_value or "canceling statement" in text_value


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
    session: AsyncSession,
    *names: str,
    timeout_error: Optional[Callable[[], Exception]] = None,
) -> AsyncIterator[None]:
    """Захватить advisory locks по именам (None/пустые имена игнорируются).

    Вложенный вызов с уже удерживаемыми ключами не открывает второе
    соединение. Новые ключи во вложенном вызове запрещены: это защищает от
    случайного нарушения порядка захвата и дедлайнов.

    Соединение для блокировки берётся из отдельного NullPool-движка с тем же
    URL, а не из пула бизнес-сессии. Иначе при маленьком пуле (например,
    pool_size=2) ожидающая операция занимала бы соединение пула под advisory
    lock, а удерживающая lock операция не могла бы получить второе соединение
    под бизнес-запрос — возникает взаимное ожидание. Вызывающий код обязан
    завершить транзакцию бизнес-сессии (rollback/commit) до входа сюда.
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

    base_engine = _get_engine(session)
    lock_engine = create_async_engine(base_engine.url, poolclass=NullPool)
    token = _HELD_KEYS.set(frozenset(wanted))
    try:
        try:
            async with lock_engine.connect() as lock_conn:
                try:
                    async with lock_conn.begin():
                        # Ограничиваем ожидание advisory lock, чтобы зависшая
                        # внешняя операция не блокировала остальные бесконечно.
                        await lock_conn.execute(
                            text("SET LOCAL statement_timeout = '15s'")
                        )
                        for key in wanted:
                            await lock_conn.execute(
                                text("SELECT pg_advisory_xact_lock(:key)"),
                                {"key": key},
                            )
                        yield
                except DBAPIError as exc:
                    if not _is_lock_timeout(exc):
                        raise
                    if timeout_error is not None:
                        raise timeout_error() from None
                    raise TelegramLockTimeoutError(
                        "Telegram connection lock timeout"
                    ) from None
        finally:
            await lock_engine.dispose()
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
