import pytest

from backend.gateway.providers.mock_provider import MockProvider

from backend.gateway.providers.registry import (
    ProviderRegistry,
    provider_registry,
)


def test_register_provider():

    registry = ProviderRegistry()

    registry.register(
        "test-provider",
        MockProvider(),
    )

    assert registry.exists("test-provider")


def test_get_provider():

    registry = ProviderRegistry()

    provider = MockProvider()

    registry.register("test-provider", provider)

    assert registry.get("test-provider") is provider


def test_list_providers():

    registry = ProviderRegistry()

    registry.register("first", MockProvider())
    registry.register("second", MockProvider())

    assert registry.list_providers() == [
        "first",
        "second",
    ]


def test_duplicate_provider_rejected():

    registry = ProviderRegistry()

    registry.register("first", MockProvider())

    with pytest.raises(ValueError):
        registry.register("first", MockProvider())


def test_unknown_provider_rejected():

    registry = ProviderRegistry()

    with pytest.raises(ValueError):
        registry.get("unknown-provider")


def test_empty_provider_name_rejected():

    registry = ProviderRegistry()

    with pytest.raises(ValueError):
        registry.register("", MockProvider())


def test_default_providers_registered():

    assert provider_registry.exists("mock-primary")

    assert provider_registry.exists("mock-secondary")