import logging
from typing import Optional

from redis.asyncio import Redis

from app.core.config import settings

logger = logging.getLogger(__name__)

_redis: Optional[Redis] = None


def _redis_client() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
    return _redis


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
        return bool(
            await _redis_client().eval(
                _ACQUIRE,
                1,
                _key(customer_id),
                settings.TENANT_MAX_CONCURRENT_HEAVY_TASKS,
                settings.TENANT_SLOT_TTL_SECONDS,
            )
            == 1
        )
    except Exception:
        logger.warning(
            "tenant slot acquire failed (redis down?) -> deny (fail-closed)",
            exc_info=True,
        )
        return False


async def release_tenant_slot(customer_id: str) -> None:
    try:
        await _redis_client().eval(_RELEASE, 1, _key(customer_id))
    except Exception:
        logger.warning("tenant slot release failed", exc_info=True)
