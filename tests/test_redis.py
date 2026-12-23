from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from backend.gateway.main import app
from backend.shared.redis_client import (
    create_redis_client,
    get_redis,
)


pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis_client():

    client = create_redis_client()

    try:
        yield client

    finally:
        await client.aclose()


@pytest.fixture
async def redis_key(redis_client):

    key = f"tomato:test:{uuid4().hex}"

    try:
        yield key

    finally:
        await redis_client.delete(key)


async def test_redis_connection(redis_client):

    result = await redis_client.ping()

    assert result is True


async def test_redis_write_and_read(redis_client, redis_key):

    await redis_client.set(
        redis_key,
        "Hello Tomato",
        ex=60,
    )

    value = await redis_client.get(redis_key)

    assert value == "Hello Tomato"


async def test_redis_expiration_configured(
    redis_client,
    redis_key,
):

    await redis_client.set(
        redis_key,
        "temporary",
        ex=60,
    )

    ttl = await redis_client.ttl(redis_key)

    assert 0 < ttl <= 60


async def test_redis_delete(redis_client, redis_key):

    await redis_client.set(
        redis_key,
        "temporary",
        ex=60,
    )

    deleted = await redis_client.delete(redis_key)

    assert deleted == 1
    assert await redis_client.get(redis_key) is None


async def test_redis_counter(redis_client, redis_key):

    await redis_client.set(redis_key, 0, ex=60)

    first = await redis_client.incr(redis_key)
    second = await redis_client.incr(redis_key)
    third = await redis_client.incr(redis_key)

    assert first == 1
    assert second == 2
    assert third == 3


async def test_redis_missing_key(redis_client, redis_key):

    value = await redis_client.get(redis_key)

    assert value is None


async def test_readiness_success():

    async with app.router.lifespan_context(app):

        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:

            response = await client.get("/ready")

    assert response.status_code == 200

    assert response.json() == {
        "status": "ready",
        "redis": "connected",
    }


async def test_readiness_redis_unavailable(monkeypatch):

    unavailable_redis = AsyncMock()

    unavailable_redis.ping.side_effect = (
        RedisConnectionError("Connection unavailable")
    )

    async def override_redis():
        return unavailable_redis

    monkeypatch.setitem(
        app.dependency_overrides,
        get_redis,
        override_redis,
    )

    transport = ASGITransport(app=app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:

        response = await client.get("/ready")

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Redis is unavailable",
    }