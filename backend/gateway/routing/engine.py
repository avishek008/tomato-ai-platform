from decimal import Decimal

from backend.gateway.providers.registry import (
    ProviderRegistry,
    provider_registry,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
    ProviderMetadata,
)


class RoutingEngine:

    def __init__(
        self,
        registry: ProviderRegistry | None = None,
        metadata: dict[str, ProviderMetadata] | None = None,
    ):

        self.registry = (
            registry
            if registry is not None
            else provider_registry
        )

        self.metadata = (
            metadata
            if metadata is not None
            else PROVIDER_METADATA
        )

    @staticmethod
    def estimate_cost(
        provider: ProviderMetadata,
        input_tokens: int,
        output_tokens: int,
    ) -> Decimal:

        input_cost = (
            provider.input_cost_per_million
            * input_tokens
        )

        output_cost = (
            provider.output_cost_per_million
            * output_tokens
        )

        return (
            input_cost + output_cost
        ) / Decimal("1000000")

    def rank_providers(
        self,
        policy: str,
        requested_model: str,
        input_tokens: int = 100,
        output_tokens: int = 100,
    ) -> list[str]:

        providers = [
            self.metadata[name]
            for name in self.registry.list_providers()
        ]

        if policy == "cheapest":

            providers.sort(
                key=lambda provider: self.estimate_cost(
                    provider,
                    input_tokens,
                    output_tokens,
                )
            )

        elif policy == "fastest":

            providers.sort(
                key=lambda provider: provider.latency_ms
            )

        elif policy == "best_quality":

            providers.sort(
                key=lambda provider: provider.quality_score,
                reverse=True,
            )

        else:

            raise ValueError(
                f"Unsupported routing policy: {policy}"
            )

        for provider in providers:

            if requested_model in (
                provider.name,
                provider.model,
            ):

                providers.remove(provider)

                providers.insert(0, provider)

                break

        return [
            provider.name
            for provider in providers
        ]


routing_engine = RoutingEngine()