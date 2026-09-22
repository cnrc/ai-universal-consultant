import logging
import uuid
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


# KEYS[1]=counter, KEYS[2]=owner; ARGV[1]=limit, ARGV[2]=token, ARGV[3]=ttl.
# Если owner-ключ уже существует (redelivery того же task id / повторный
# acquire того же владельца) — обновляем token и НЕ инкрементируем счётчик:
# capacity у такого владельца уже учтена.
_ACQUIRE = """
local existing = redis.call('GET', KEYS[2])
if existing then
  redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
  redis.call('EXPIRE', KEYS[1], ARGV[3])
  return 1
end
local cur = redis.call('INCR', KEYS[1])
if cur > tonumber(ARGV[1]) then
  redis.call('DECR', KEYS[1])
  return 0
end
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
return 1
"""
# KEYS[1]=counter, KEYS[2]=owner; ARGV[1]=token ('' = force, без проверки).
# DECR выполняется ТОЛЬКО если owner-ключ существует и (для holder-релиза)
# его token совпадает: тот, кто первым удалил owner-ключ, забирает capacity,
# второй вызов (finally устаревшего worker'а или повторный cancel/reconcile)
# становится no-op. Это исключает двойное освобождение чужого слота.
_RELEASE = """
local token = redis.call('GET', KEYS[2])
if not token then
  return 0
end
if ARGV[1] ~= '' and token ~= ARGV[1] then
  return 0
end
redis.call('DEL', KEYS[2])
local cur = redis.call('GET', KEYS[1])
if cur and tonumber(cur) > 0 then
  redis.call('DECR', KEYS[1])
end
return 1
"""


def _counter_key(customer_id: str) -> str:
    return f"tenant_slot:heavy:{customer_id}"


def _owner_key(customer_id: str, owner_id: str) -> str:
    return f"tenant_slot:owner:{customer_id}:{owner_id}"


async def acquire_tenant_slot(
    customer_id: str,
    *,
    owner_id: str | None = None,
    token: str | None = None,
) -> bool:
    """Захватить слот для владельца (owner_id — Celery task id).

    Возвращает True при выделенном capacity; для последующего release
    holder должен передать тот же token. owner_id/token не заданы —
    владельцем считается сам token (вызов без привязки к задаче).
    """
    token = token or uuid.uuid4().hex
    owner = owner_id or token
    try:
        async with _redis_client() as client:
            result = await client.eval(
                _ACQUIRE,
                2,
                _counter_key(customer_id),
                _owner_key(customer_id, str(owner)),
                settings.TENANT_MAX_CONCURRENT_HEAVY_TASKS,
                token,
                settings.TENANT_SLOT_TTL_SECONDS,
            )
            return bool(result == 1)
    except Exception:
        logger.warning(
            "tenant slot acquire failed (redis down?) -> deny (fail-closed)",
            exc_info=True,
        )
        return False


async def release_tenant_slot(
    customer_id: str, *, owner_id: str, token: str
) -> bool:
    """Holder-релиз: capacity снимается только при совпадении token.

    Если слот уже force-released (cancel/reconcile) или перехвачен другой
    delivery'ем того же task id — owner-ключ отсутствует/чужой → no-op.
    """
    return await _release_slot(customer_id, owner_id=owner_id, token=token)


async def force_release_tenant_slot(customer_id: str, *, owner_id: str) -> bool:
    """Внешний релиз (cancel/reconcile): снимает capacity по owner_id.

    Идемпотентен: работает только пока owner-ключ существует, поэтому
    безопасен рядом с finally живого worker'а (DECR ровно один раз).
    """
    return await _release_slot(customer_id, owner_id=owner_id, token="")


async def _release_slot(customer_id: str, *, owner_id: str, token: str) -> bool:
    try:
        async with _redis_client() as client:
            result = await client.eval(
                _RELEASE,
                2,
                _counter_key(customer_id),
                _owner_key(customer_id, owner_id),
                token,
            )
            return bool(result == 1)
    except Exception:
        logger.warning("tenant slot release failed", exc_info=True)
        return False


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
        - Slot ownership = owner-ключ (task id) + token в Redis: capacity
          снимается ровно один раз — holder- finally и внешние
          force-release (cancel/reconcile) не могут уменьшить счётчик дважды
          или освободить уже чужой слот.
        - Slot is released only by the holder (acquired flag + token match).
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
    token = uuid.uuid4().hex
    task_id = task.request.id if task is not None else None
    owner_id = str(task_id) if task_id else token
    acquired = False
    try:
        acquired = await acquire_tenant_slot(
            customer_id, owner_id=owner_id, token=token
        )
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
            await release_tenant_slot(
                customer_id, owner_id=owner_id, token=token
            )
