"""Юнит-тесты tenant-ограничителя тяжёлых задач.

Ключевое поведение: при ошибке Redis acquire_tenant_slot уходит в fail-closed
(возвращает False), а не отключает ограничение. Без Postgres/Redis — мокается
клиент через app.tasks.tenant_limit._redis_client.
"""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.tasks.tenant_limit import acquire_tenant_slot


def _mock_redis(eval_return=None, eval_side_effect=None) -> MagicMock:
    redis = MagicMock()
    if eval_side_effect is not None:
        redis.eval = AsyncMock(side_effect=eval_side_effect)
    else:
        redis.eval = AsyncMock(return_value=eval_return)
    # поддержка `async with _redis_client() as client:`
    redis.__aenter__.return_value = redis
    redis.__aexit__.return_value = None
    return redis


@pytest.fixture
def customer_id() -> str:
    return "cust-123"


@patch("app.tasks.tenant_limit._redis_client")
async def test_acquire_true_when_slot_granted(mock_client, customer_id):
    mock_client.return_value = _mock_redis(eval_return=1)

    assert await acquire_tenant_slot(customer_id) is True


@patch("app.tasks.tenant_limit._redis_client")
async def test_acquire_false_when_limit_reached(mock_client, customer_id):
    mock_client.return_value = _mock_redis(eval_return=0)

    assert await acquire_tenant_slot(customer_id) is False


@patch("app.tasks.tenant_limit._redis_client")
async def test_acquire_fails_closed_on_redis_error(mock_client, customer_id, caplog):
    mock_client.return_value = _mock_redis(eval_side_effect=Exception("redis down"))

    with caplog.at_level(logging.WARNING, logger="app.tasks.tenant_limit"):
        result = await acquire_tenant_slot(customer_id)

    # fail-closed: при недоступности Redis новая тяжёлая задача НЕ разрешается
    assert result is False
    assert "fail-closed" in caplog.text


@patch("app.tasks.tenant_limit._redis_client")
async def test_acquire_passes_correct_key_and_args(mock_client, customer_id):
    redis = _mock_redis(eval_return=1)
    mock_client.return_value = redis

    await acquire_tenant_slot(customer_id)

    args, kwargs = redis.eval.call_args
    # KEYS[1] формируется как tenant_slot:heavy:<customer_id>
    assert args[0].strip().startswith("local cur")
    assert args[2] == f"tenant_slot:heavy:{customer_id}"
