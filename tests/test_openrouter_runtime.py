from decimal import Decimal

import httpx
import pytest

from backend.gateway.providers.factory import create_provider_runtime
from backend.gateway.providers.openrouter_provider import OpenRouterProvider
from backend.gateway.routing.engine import RoutingEngine
from backend.shared.config import Settings


def settings(**overrides):
    values = dict(
        db_password="unused", provider_mode="live", active_providers="groq,openrouter",
        groq_api_key="fake-groq", gemini_api_key="", openrouter_api_key="fake-openrouter",
        groq_model="openai/gpt-oss-20b", gemini_model="disabled",
        openrouter_model="liquid/lfm-3-1.7b:free",
    )
    return Settings(_env_file=None, **{**values, **overrides})


@pytest.mark.anyio
async def test_opt_in_runtime():
    async with httpx.AsyncClient() as client:
        runtime = create_provider_runtime(settings(), client)
        assert runtime.registry.list_providers() == ["groq", "openrouter"]
        assert isinstance(runtime.registry.get("openrouter"), OpenRouterProvider)
        info = runtime.metadata["openrouter"]
        assert info.input_cost_per_million == info.output_cost_per_million == Decimal("0")
        engine = RoutingEngine(registry=runtime.registry, metadata=runtime.metadata)
        assert engine.rank_providers(policy="cheapest", requested_model="auto") == [
            "openrouter", "groq"
        ]
        assert engine.rank_providers(policy="fastest", requested_model="auto")[0] == "groq"
        assert engine.rank_providers(policy="cheapest", requested_model="groq")[0] == "groq"


@pytest.mark.anyio
@pytest.mark.parametrize("updates", [
    {"active_providers": "groq,groq"},
    {"active_providers": "groq,unknown"},
    {"active_providers": "groq,"},
    {"openrouter_model": "openrouter/free"},
    {"openrouter_model": "vendor/paid"},
    {"openrouter_api_key": " "},
])
async def test_invalid_live_config(updates):
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError):
            create_provider_runtime(settings(**updates), client)
