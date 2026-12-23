from backend.gateway.providers.base import BaseLLMProvider
from backend.gateway.providers.mock_provider import MockProvider


class ProviderRegistry:

    def __init__(self):

        self._providers: dict[str, BaseLLMProvider] = {}

    def register(
        self,
        name: str,
        provider: BaseLLMProvider,
    ) -> None:

        if not name.strip():
            raise ValueError("Provider name cannot be empty")

        if name in self._providers:
            raise ValueError(
                f"Provider '{name}' is already registered"
            )

        self._providers[name] = provider

    def get(self, name: str) -> BaseLLMProvider:

        if name not in self._providers:
            raise ValueError(
                f"Provider '{name}' is not registered"
            )

        return self._providers[name]

    def list_providers(self) -> list[str]:

        return list(self._providers.keys())

    def exists(self, name: str) -> bool:

        return name in self._providers


provider_registry = ProviderRegistry()


provider_registry.register(
    "mock-primary",
    MockProvider("mock-model"),
)


provider_registry.register(
    "mock-secondary",
    MockProvider("mock-backup-model"),
)