from dataclasses import dataclass

import httpx

from backend.gateway.providers.gemini_provider import GeminiProvider
from backend.gateway.providers.groq_provider import GroqProvider
from backend.gateway.providers.openrouter_provider import OpenRouterProvider
from backend.gateway.providers.registry import ProviderRegistry, provider_registry
from backend.gateway.routing.metadata import (
    PROVIDER_METADATA, ProviderMetadata, build_live_metadata,
)
from backend.shared.config import Settings


@dataclass(frozen=True, slots=True)
class ProviderRuntime:
    """Configured providers and their routing metadata."""
    registry: ProviderRegistry
    metadata: dict[str, ProviderMetadata]
    mode: str


def create_provider_runtime(settings: Settings, client: httpx.AsyncClient) -> ProviderRuntime:
    if settings.provider_mode == "mock":
        return ProviderRuntime(provider_registry, PROVIDER_METADATA, "mock")
    if settings.provider_mode != "live":
        raise ValueError("Unsupported provider mode")

    names = tuple(part.strip().lower() for part in settings.active_providers.split(","))
    metadata = build_live_metadata(
        usd_to_inr=settings.usd_to_inr,
        groq_model=settings.groq_model,
        gemini_model=settings.gemini_model,
        active_providers=names,
        openrouter_model=settings.openrouter_model,
    )
    adapters = {
        "groq": ("Groq", GroqProvider),
        "gemini": ("Gemini", GeminiProvider),
        "openrouter": ("OpenRouter", OpenRouterProvider),
    }
    registry = ProviderRegistry()
    for name in names:
        label, adapter = adapters[name]
        key = getattr(settings, f"{name}_api_key")
        if not key.get_secret_value().strip():
            raise ValueError(f"{label} API key is required in live mode")
        registry.register(name, adapter(client=client, api_key=key, model_name=metadata[name].model))

    if set(registry.list_providers()) != set(metadata):
        raise ValueError("Provider registry and metadata mismatch")
    return ProviderRuntime(registry, metadata, "live")
