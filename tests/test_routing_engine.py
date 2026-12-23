from decimal import Decimal

import pytest

from backend.gateway.routing.engine import routing_engine

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
)


def test_cheapest_routing():

    providers = routing_engine.rank_providers(
        policy="cheapest",
        requested_model="auto",
    )

    assert providers == [
        "mock-primary",
        "mock-secondary",
    ]


def test_fastest_routing():

    providers = routing_engine.rank_providers(
        policy="fastest",
        requested_model="auto",
    )

    assert providers[0] == "mock-secondary"


def test_best_quality_routing():

    providers = routing_engine.rank_providers(
        policy="best_quality",
        requested_model="auto",
    )

    assert providers[0] == "mock-secondary"


def test_unknown_model_uses_policy():

    providers = routing_engine.rank_providers(
        policy="fastest",
        requested_model="unknown-model",
    )

    assert providers[0] == "mock-secondary"


def test_explicit_model_selection():

    providers = routing_engine.rank_providers(
        policy="cheapest",
        requested_model="mock-backup-model",
    )

    assert providers[0] == "mock-secondary"


def test_invalid_policy():

    with pytest.raises(ValueError):

        routing_engine.rank_providers(
            policy="invalid",
            requested_model="auto",
        )


def test_cost_estimation():

    provider = PROVIDER_METADATA["mock-primary"]

    cost = routing_engine.estimate_cost(
        provider=provider,
        input_tokens=1000,
        output_tokens=500,
    )

    assert cost == Decimal("0.025")


def test_zero_token_cost():

    provider = PROVIDER_METADATA["mock-primary"]

    cost = routing_engine.estimate_cost(
        provider=provider,
        input_tokens=0,
        output_tokens=0,
    )

    assert cost == Decimal("0")