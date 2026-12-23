import pytest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    create_async_engine,
)

from backend.gateway.router import router as chat_router

from sqlalchemy.pool import NullPool

from backend.control_plane.router import router as eval_router
from backend.shared.config import get_settings
from backend.shared.database import get_db
from backend.gateway.routing.executor import provider_executor

from backend.gateway.resilience.circuit_breaker import (
    CircuitBreaker,
)

from uuid import uuid4

from backend.shared.redis_client import create_redis_client

from backend.gateway.limits.rate_limiter import (
    SlidingWindowRateLimiter,
)

from backend.gateway.resilience.retry import RetryPolicy

from backend.gateway.providers.registry import (
    provider_registry,
)

@pytest.fixture
def anyio_backend():
    return "asyncio"

@pytest.fixture
async def test_redis(monkeypatch):

    redis = create_redis_client()

    namespace = uuid4().hex

    created_keys = set()

    def build_test_key(api_key_id):

        key = (
            f"tomato:test:{namespace}:"
            f"ratelimit:{api_key_id}"
        )

        created_keys.add(key)

        return key

    monkeypatch.setattr(
        SlidingWindowRateLimiter,
        "build_key",
        staticmethod(build_test_key),
    )

    try:
        yield redis

    finally:
        try:
            if created_keys:
                await redis.delete(*created_keys)

        finally:
            await redis.aclose()


@pytest.fixture
async def db_connection():

    settings = get_settings()

    test_engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        echo=False,
        hide_parameters=True,
    )

    try:
        async with test_engine.connect() as connection:

            transaction = await connection.begin()

            try:
                yield connection

            finally:
                if transaction.is_active:
                    await transaction.rollback()

    finally:
        await test_engine.dispose()


@pytest.fixture
async def eval_client(db_connection, test_redis):

    test_app = FastAPI()

    test_app.state.redis = test_redis

    test_app.include_router(eval_router)
    test_app.include_router(chat_router)

    async def override_get_db():

        async with AsyncSession(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as session:

            yield session

    test_app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=test_app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:

        yield client

@pytest.fixture
async def authenticated_client(eval_client):

    response = await eval_client.post(
        "/api/eval/team",
        json={
            "rpm": 60,
            "budget_inr": 500,
        },
    )

    assert response.status_code == 200

    api_key = response.json()["api_key"]

    eval_client.headers["Authorization"] = (
        f"Bearer {api_key}"
    )

    yield eval_client    

@pytest.fixture(autouse=True)
def isolate_provider_resilience(monkeypatch):

    fresh_breakers = {
        name: CircuitBreaker()
        for name in provider_registry.list_providers()
    }

    monkeypatch.setattr(
        provider_executor,
        "breakers",
        fresh_breakers,
    )

    monkeypatch.setattr(
        provider_executor,
        "retry",
        RetryPolicy(
            base_delay=0.001,
        ),
    )    