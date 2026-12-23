from dataclasses import dataclass

import httpx

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.registry import (
    ProviderRegistry,
    provider_registry,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
    ProviderMetadata,
    build_live_metadata,
)

from backend.shared.config import Settings


@dataclass(frozen=True, slots=True)
class ProviderRuntime:
    """Configured providers and their routing metadata."""

    registry: ProviderRegistry

    metadata: dict[str, ProviderMetadata]

    mode: str


def create_provider_runtime(
    settings: Settings,
    client: httpx.AsyncClient,
) -> ProviderRuntime:

    if settings.provider_mode == "mock":

        return ProviderRuntime(
            registry=provider_registry,
            metadata=PROVIDER_METADATA,
            mode="mock",
        )

    if settings.provider_mode != "live":

        raise ValueError(
            "Unsupported provider mode"
        )

    registry = ProviderRegistry()

    metadata = build_live_metadata(
        usd_to_inr=settings.usd_to_inr,
        groq_model=settings.groq_model,
        gemini_model=settings.gemini_model,
    )

    if not settings.groq_api_key.get_secret_value().strip():

        raise ValueError(
            "Groq API key is required in live mode"
        )

    if not settings.gemini_api_key.get_secret_value().strip():

        raise ValueError(
            "Gemini API key is required in live mode"
        )

    registry.register(
        "groq",
        GroqProvider(
            client=client,
            api_key=settings.groq_api_key,
            model_name=settings.groq_model,
        ),
    )

    registry.register(
        "gemini",
        GeminiProvider(
            client=client,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
        ),
    )

    if set(registry.list_providers()) != set(metadata):

        raise ValueError(
            "Provider registry and metadata mismatch"
        )

    return ProviderRuntime(
        registry=registry,
        metadata=metadata,
        mode="live",
    )