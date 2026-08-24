import logging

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
