"""Юнит-тесты tenant-ограничителя тяжёлых задач.

Ключевое поведение: при ошибке Redis acquire_tenant_slot уходит в fail-closed
(возвращает False), а не отключает ограничение. Без Postgres/Redis — мокается
клиент через app.tasks.tenant_limit._redis_client.
"""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.tasks.tenant_limit import (
    acquire_tenant_slot,
    force_release_tenant_slot,
    release_tenant_slot,
)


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

    await acquire_tenant_slot(customer_id, owner_id="task-1", token="tok-1")

    args, _ = redis.eval.call_args
    script, numkeys, counter_key, owner_key, limit, token, ttl = args
    # KEYS[1] формируется как tenant_slot:heavy:<customer_id>
    assert script.strip().startswith("local existing")
    assert numkeys == 2
    assert counter_key == f"tenant_slot:heavy:{customer_id}"
    assert owner_key == f"tenant_slot:owner:{customer_id}:task-1"
    assert token == "tok-1"
    assert ttl is not None
    assert limit is not None


@patch("app.tasks.tenant_limit._redis_client")
async def test_acquire_generates_token_when_not_provided(mock_client, customer_id):
    redis = _mock_redis(eval_return=1)
    mock_client.return_value = redis

    assert await acquire_tenant_slot(customer_id, owner_id="task-1") is True

    args, _ = redis.eval.call_args
    token = args[5]
    assert isinstance(token, str) and token


@patch("app.tasks.tenant_limit._redis_client")
async def test_release_holder_passes_owner_and_token(mock_client, customer_id):
    redis = _mock_redis(eval_return=1)
    mock_client.return_value = redis

    result = await release_tenant_slot(
        customer_id, owner_id="task-1", token="tok-1"
    )

    assert result is True
    args, _ = redis.eval.call_args
    script, numkeys, counter_key, owner_key, token = args
    assert script.strip().startswith("local token")
    assert numkeys == 2
    assert counter_key == f"tenant_slot:heavy:{customer_id}"
    assert owner_key == f"tenant_slot:owner:{customer_id}:task-1"
    assert token == "tok-1"


@patch("app.tasks.tenant_limit._redis_client")
async def test_release_returns_false_when_owner_already_gone(
    mock_client, customer_id
):
    redis = _mock_redis(eval_return=0)
    mock_client.return_value = redis

    result = await release_tenant_slot(
        customer_id, owner_id="task-1", token="tok-1"
    )

    assert result is False


@patch("app.tasks.tenant_limit._redis_client")
async def test_force_release_passes_empty_token(mock_client, customer_id):
    redis = _mock_redis(eval_return=1)
    mock_client.return_value = redis

    result = await force_release_tenant_slot(customer_id, owner_id="task-1")

    assert result is True
    args, _ = redis.eval.call_args
    assert args[3] == f"tenant_slot:owner:{customer_id}:task-1"
    # '' отключает проверку token: force-release работает по owner_id
    assert args[4] == ""


@patch("app.tasks.tenant_limit._redis_client")
async def test_force_release_is_noop_when_owner_missing(mock_client, customer_id):
    redis = _mock_redis(eval_return=0)
    mock_client.return_value = redis

    result = await force_release_tenant_slot(customer_id, owner_id="task-1")

    assert result is False


@patch("app.tasks.tenant_limit._redis_client")
async def test_release_fails_open_on_redis_error(mock_client, customer_id, caplog):
    mock_client.return_value = _mock_redis(eval_side_effect=Exception("redis down"))

    with caplog.at_level(logging.WARNING, logger="app.tasks.tenant_limit"):
        result = await release_tenant_slot(
            customer_id, owner_id="task-1", token="tok-1"
        )

    # release fail-open: слот подстрахуется TTL, падение задачи из-за
    # недоступного Redis не нужно
    assert result is False
    assert "release failed" in caplog.text
