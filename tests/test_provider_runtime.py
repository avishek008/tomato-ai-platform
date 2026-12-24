from unittest.mock import AsyncMock

import httpx
import pytest

from fastapi import FastAPI
from pydantic import SecretStr

from backend.gateway import main as gateway_main

from backend.control_plane.router import (
    router as eval_router,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.executor import (
    ProviderExecutor,
)

from backend.shared.config import get_settings


pytestmark = pytest.mark.anyio


@pytest.fixture
def runtime_settings():

    return get_settings().model_copy(
        update={
            "provider_mode": "live",
            "active_providers": "groq,gemini",
            "groq_api_key": SecretStr("test-groq-key"),
            "gemini_api_key": SecretStr("test-gemini-key"),
            "groq_model": "openai/gpt-oss-20b",
            "gemini_model": "gemini-3.1-flash-lite",
        }
    )


@pytest.fixture
async def live_app(
    monkeypatch,
    runtime_settings,
):

    monkeypatch.setattr(
        gateway_main,
        "settings",
        runtime_settings,
    )

    redis = AsyncMock()

    monkeypatch.setattr(
        gateway_main,
        "create_redis_client",
        lambda: redis,
    )

    app = FastAPI(
        lifespan=gateway_main.lifespan,
    )

    app.include_router(eval_router)

    async with app.router.lifespan_context(app):

        yield app


async def test_live_runtime_mode(live_app):

    assert (
        live_app.state.provider_runtime.mode
        == "live"
    )


async def test_live_runtime_registry(live_app):

    registry = live_app.state.provider_registry

    assert registry.list_providers() == [
        "groq",
        "gemini",
    ]


async def test_live_executor_initialized(live_app):

    executor = live_app.state.provider_executor

    assert isinstance(
        executor,
        ProviderExecutor,
    )


async def test_executor_uses_runtime_registry(live_app):

    executor = live_app.state.provider_executor

    assert (
        executor.registry
        is live_app.state.provider_registry
    )


async def test_executor_uses_runtime_engine(live_app):

    executor = live_app.state.provider_executor

    assert (
        executor.engine
        is live_app.state.routing_engine
    )


async def test_live_circuit_breakers(live_app):

    executor = live_app.state.provider_executor

    assert set(executor.breakers) == {
        "groq",
        "gemini",
    }


async def test_independent_circuit_breakers(live_app):

    breakers = live_app.state.provider_executor.breakers

    assert breakers["groq"] is not breakers["gemini"]


async def test_live_registry_isolation(live_app):

    assert (
        live_app.state.provider_registry
        is not provider_registry
    )

    assert provider_registry.list_providers() == [
        "mock-primary",
        "mock-secondary",
    ]


async def test_live_cheapest_routing(live_app):

    engine = live_app.state.routing_engine

    assert engine.rank_providers(
        "cheapest",
        "auto",
    ) == [
        "groq",
        "gemini",
    ]


async def test_live_quality_routing(live_app):

    engine = live_app.state.routing_engine

    assert engine.rank_providers(
        "best_quality",
        "auto",
    ) == [
        "gemini",
        "groq",
    ]


async def test_live_provider_discovery(live_app):

    transport = httpx.ASGITransport(
        app=live_app,
    )

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:

        response = await client.get(
            "/api/eval/providers"
        )

    assert response.status_code == 200

    assert response.json() == {
        "providers": [
            "groq",
            "gemini",
        ]
    }


async def test_mock_runtime_initialization(
    monkeypatch,
    runtime_settings,
):

    settings = runtime_settings.model_copy(
        update={
            "provider_mode": "mock",
        }
    )

    monkeypatch.setattr(
        gateway_main,
        "settings",
        settings,
    )

    redis = AsyncMock()

    monkeypatch.setattr(
        gateway_main,
        "create_redis_client",
        lambda: redis,
    )

    app = FastAPI(
        lifespan=gateway_main.lifespan,
    )

    async with app.router.lifespan_context(app):

        assert app.state.provider_runtime.mode == "mock"

        assert (
            app.state.provider_registry.list_providers()
            == [
                "mock-primary",
                "mock-secondary",
            ]
        )


async def test_redis_shutdown(
    monkeypatch,
    runtime_settings,
):

    monkeypatch.setattr(
        gateway_main,
        "settings",
        runtime_settings,
    )

    redis = AsyncMock()

    monkeypatch.setattr(
        gateway_main,
        "create_redis_client",
        lambda: redis,
    )

    app = FastAPI(
        lifespan=gateway_main.lifespan,
    )

    async with app.router.lifespan_context(app):

        redis.aclose.assert_not_awaited()

    redis.aclose.assert_awaited_once() 