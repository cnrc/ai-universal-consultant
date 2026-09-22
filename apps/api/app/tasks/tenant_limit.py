import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from celery import Task
from redis.asyncio import Redis

from app.core.config import settings

logger = logging.getLogger(__name__)


def _redis_client() -> Redis:
    # Новый клиент на каждый вызов: redis.asyncio привязывает пул соединений к
    # event loop в момент подключения. В prefork-воркере Celery каждый вызов идёт
    # внутри своего asyncio.run() с отдельным loop, поэтому кэшировать клиент
    # нельзя — иначе получаем "Future attached to a different loop" /
    # "Event loop is closed".
    return Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)


_ACQUIRE = """
local cur = redis.call('INCR', KEYS[1])
if cur > tonumber(ARGV[1]) then
  redis.call('DECR', KEYS[1])
  return 0
end
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""
_RELEASE = """
local cur = redis.call('GET', KEYS[1])
if cur and tonumber(cur) > 0 then
  redis.call('DECR', KEYS[1])
end
return 1
"""


def _key(customer_id: str) -> str:
    return f"tenant_slot:heavy:{customer_id}"


async def acquire_tenant_slot(customer_id: str) -> bool:
    try:
        async with _redis_client() as client:
            result = await client.eval(
                _ACQUIRE,
                1,
                _key(customer_id),
                settings.TENANT_MAX_CONCURRENT_HEAVY_TASKS,
                settings.TENANT_SLOT_TTL_SECONDS,
            )
            return bool(result == 1)
    except Exception:
        logger.warning(
            "tenant slot acquire failed (redis down?) -> deny (fail-closed)",
            exc_info=True,
        )
        return False


async def release_tenant_slot(customer_id: str) -> None:
    try:
        async with _redis_client() as client:
            await client.eval(_RELEASE, 1, _key(customer_id))
    except Exception:
        logger.warning("tenant slot release failed", exc_info=True)


class TenantSlotUnavailableError(Exception):
    """Тяжёлая операция тенанта не смогла захватить слот за отведённое число попыток.

    Отдельный тип (не RuntimeError/MaxRetriesExceededError) нужен, чтобы task-обёртки
    могли поймать его отдельной веткой except и НЕ делать retry по исчерпании.
    """

    def __init__(
        self,
        customer_id: str,
        attempts: int,
        countdown: int,
    ) -> None:
        self.customer_id: str = customer_id
        self.attempts: int = attempts
        self.countdown: int = countdown
        super().__init__(
            f"Tenant slot unavailable for customer {customer_id} "
            + f"after {attempts} attempts (~{attempts * countdown}s)"
        )


@asynccontextmanager
async def tenant_slot(
    customer_id: str,
    task: Task | None = None,
    max_retries: int = 40,
    countdown: int = 15,
) -> AsyncGenerator[None, None]:
    """Async context manager for tenant heavy-task slot ownership.

    Guarantees:
        - Slot is released only by the holder (acquired flag).
        - A retry attempt does not release a slot it never acquired.
        - An error before acquire results in no release.
        - An error after acquire guarantees release (via finally).
        - The Celery worker is never blocked waiting for a slot: on
          contention the task re-schedules itself via ``task.retry(
          countdown=...)`` — each delivery is a short attempt, so soft/hard
          time limits are never approached while waiting.
        - After ``max_retries`` failed wait attempts (the exhaustion check
          mirrors celery's own ``request.retries + 1 > max_retries``) raises
          :class:`TenantSlotUnavailableError` so task wrappers can finalize
          the document with code TENANT_SLOT_UNAVAILABLE.

    Note: wait retries increment the same ``request.retries`` counter that
    body-failure retries use (celery semantics), so waits share the task's
    overall retry budget.
    """
    acquired = False
    try:
        acquired = await acquire_tenant_slot(customer_id)
        if not acquired:
            if task is None:
                raise TenantSlotUnavailableError(
                    customer_id=customer_id,
                    attempts=max_retries,
                    countdown=countdown,
                )
            if task.request.retries + 1 > max_retries:
                raise TenantSlotUnavailableError(
                    customer_id=customer_id,
                    attempts=max_retries,
                    countdown=countdown,
                )
            raise task.retry(countdown=countdown, max_retries=max_retries)
        yield
    finally:
        if acquired:
            await release_tenant_slot(customer_id)
