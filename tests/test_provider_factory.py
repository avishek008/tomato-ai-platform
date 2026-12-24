from decimal import Decimal

import httpx
import pytest

from pydantic import SecretStr

from backend.gateway.providers.factory import (
    create_provider_runtime,
)

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.engine import (
    RoutingEngine,
)

from backend.gateway.routing.metadata import (
    build_live_metadata,
)

from backend.shared.config import get_settings


pytestmark = pytest.mark.anyio


@pytest.fixture
async def http_client():

    async def handler(request):

        raise AssertionError(
            "Factory tests must not call external providers"
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        yield client


@pytest.fixture
def live_settings():

    return get_settings().model_copy(
        update={
            "provider_mode": "live",
            "active_providers": "groq,gemini",
            "groq_api_key": SecretStr("test-groq-key"),
            "gemini_api_key": SecretStr("test-gemini-key"),
            "groq_model": "openai/gpt-oss-20b",
            "gemini_model": "gemini-3.1-flash-lite",
            "usd_to_inr": Decimal("90"),
        }
    )


async def test_mock_runtime(http_client):

    settings = get_settings().model_copy(
        update={"provider_mode": "mock"}
    )

    runtime = create_provider_runtime(
        settings,
        http_client,
    )

    assert runtime.mode == "mock"

    assert runtime.registry.list_providers() == [
        "mock-primary",
        "mock-secondary",
    ]


async def test_live_runtime(
    http_client,
    live_settings,
):

    runtime = create_provider_runtime(
        live_settings,
        http_client,
    )

    assert runtime.mode == "live"

    assert runtime.registry.list_providers() == [
        "groq",
        "gemini",
    ]


async def test_groq_adapter_registered(
    http_client,
    live_settings,
):

    runtime = create_provider_runtime(
        live_settings,
        http_client,
    )

    assert isinstance(
        runtime.registry.get("groq"),
        GroqProvider,
    )


async def test_gemini_adapter_registered(
    http_client,
    live_settings,
):

    runtime = create_provider_runtime(
        live_settings,
        http_client,
    )

    assert isinstance(
        runtime.registry.get("gemini"),
        GeminiProvider,
    )


async def test_live_pricing(
    http_client,
    live_settings,
):

    runtime = create_provider_runtime(
        live_settings,
        http_client,
    )

    groq = runtime.metadata["groq"]
    gemini = runtime.metadata["gemini"]

    assert groq.input_cost_per_million == Decimal(
        "15.30"
    )

    assert groq.output_cost_per_million == Decimal(
        "32.40"
    )

    assert gemini.input_cost_per_million == Decimal(
        "22.50"
    )

    assert gemini.output_cost_per_million == Decimal(
        "135.00"
    )


@pytest.mark.parametrize(
    "key_name",
    [
        "groq_api_key",
        "gemini_api_key",
    ],
)
async def test_missing_credentials_rejected(
    http_client,
    live_settings,
    key_name,
):

    settings = live_settings.model_copy(
        update={
            key_name: SecretStr("")
        }
    )

    with pytest.raises(ValueError):

        create_provider_runtime(
            settings,
            http_client,
        )


async def test_mock_registry_remains_unchanged(
    http_client,
    live_settings,
):

    create_provider_runtime(
        live_settings,
        http_client,
    )

    assert provider_registry.list_providers() == [
        "mock-primary",
        "mock-secondary",
    ]


@pytest.mark.parametrize(
    "policy,model,expected",
    [
        (
            "cheapest",
            "auto",
            ["groq", "gemini"],
        ),
        (
            "fastest",
            "auto",
            ["groq", "gemini"],
        ),
        (
            "best_quality",
            "auto",
            ["gemini", "groq"],
        ),
        (
            "cheapest",
            "unknown-model-123",
            ["groq", "gemini"],
        ),
        (
            "cheapest",
            "gemini-3.1-flash-lite",
            ["gemini", "groq"],
        ),
        (
            "best_quality",
            "openai/gpt-oss-20b",
            ["groq", "gemini"],
        ),
    ],
)
async def test_live_routing(
    http_client,
    live_settings,
    policy,
    model,
    expected,
):

    runtime = create_provider_runtime(
        live_settings,
        http_client,
    )

    engine = RoutingEngine(
        registry=runtime.registry,
        metadata=runtime.metadata,
    )

    assert engine.rank_providers(
        policy,
        model,
    ) == expected


async def test_unconfigured_pricing_rejected():

    with pytest.raises(ValueError):

        build_live_metadata(
            usd_to_inr=Decimal("90"),
            groq_model="unknown-model",
            gemini_model="gemini-3.1-flash-lite",
        )


async def test_invalid_exchange_rate_rejected():

    with pytest.raises(ValueError):

        build_live_metadata(
            usd_to_inr=Decimal("0"),
            groq_model="openai/gpt-oss-20b",
            gemini_model="gemini-3.1-flash-lite",
        )