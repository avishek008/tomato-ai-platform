from dataclasses import replace
from decimal import Decimal

import pytest

from backend.gateway.budgets.calculator import (
    budget_calculator,
)

from backend.gateway.budgets.exceptions import (
    InvalidUsageError,
)

from backend.gateway.budgets.schemas import (
    AvailableBudget,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)


PRIMARY = PROVIDER_METADATA["mock-primary"]

SECONDARY = PROVIDER_METADATA["mock-secondary"]


def test_primary_provider_cost():

    cost = budget_calculator.calculate_cost(
        provider=PRIMARY,
        input_tokens=1000,
        output_tokens=500,
    )

    assert cost == Decimal("0.025")


def test_secondary_provider_cost():

    cost = budget_calculator.calculate_cost(
        provider=SECONDARY,
        input_tokens=1000,
        output_tokens=500,
    )

    assert cost == Decimal("0.045")


def test_zero_token_cost():

    cost = budget_calculator.calculate_cost(
        provider=PRIMARY,
        input_tokens=0,
        output_tokens=0,
    )

    assert cost == Decimal("0")


def test_one_million_input_tokens():

    cost = budget_calculator.calculate_cost(
        provider=PRIMARY,
        input_tokens=1000000,
        output_tokens=0,
    )

    assert cost == Decimal("10")


def test_one_million_output_tokens():

    cost = budget_calculator.calculate_cost(
        provider=PRIMARY,
        input_tokens=0,
        output_tokens=1000000,
    )

    assert cost == Decimal("30")


def test_reservation_calculation():

    estimate = budget_calculator.calculate_reservation(
        provider=PRIMARY,
        input_tokens=1000,
        max_output_tokens=500,
    )

    assert estimate.input_tokens == 1000
    assert estimate.max_output_tokens == 500
    assert estimate.total_tokens == 1500

    assert estimate.estimated_cost_inr == Decimal(
        "0.025"
    )


def test_actual_usage_calculation():

    actual = budget_calculator.calculate_actual_usage(
        provider=PRIMARY,
        prompt_tokens=1000,
        completion_tokens=100,
        total_tokens=1100,
    )

    assert actual.prompt_tokens == 1000
    assert actual.completion_tokens == 100
    assert actual.total_tokens == 1100

    assert actual.actual_cost_inr == Decimal(
        "0.013"
    )


def test_unused_reservation():

    estimate = budget_calculator.calculate_reservation(
        PRIMARY,
        1000,
        500,
    )

    actual = budget_calculator.calculate_actual_usage(
        PRIMARY,
        1000,
        100,
        1100,
    )

    unused_cost = (
        estimate.estimated_cost_inr
        - actual.actual_cost_inr
    )

    unused_tokens = (
        estimate.total_tokens
        - actual.total_tokens
    )

    assert unused_cost == Decimal("0.012")
    assert unused_tokens == 400


def test_available_budget():

    available = (
        budget_calculator.calculate_available_budget(
            budget_inr=Decimal("500"),
            token_budget=1000000,
            spent_inr=Decimal("100"),
            reserved_inr=Decimal("50"),
            used_tokens=200000,
            reserved_tokens=100000,
        )
    )

    assert available.available_inr == Decimal("350")
    assert available.available_tokens == 700000


@pytest.mark.parametrize(
    "money,tokens,expected",
    [
        ("500", 1000000, True),
        ("0.025", 1500, True),
        ("0.024", 1500, False),
        ("500", 1499, False),
        ("0", 1000000, False),
        ("500", 0, False),
        ("0", 0, False),
    ],
)
def test_budget_affordability(
    money,
    tokens,
    expected,
):

    available = AvailableBudget(
        available_inr=Decimal(money),
        available_tokens=tokens,
    )

    estimate = budget_calculator.calculate_reservation(
        PRIMARY,
        1000,
        500,
    )

    assert budget_calculator.can_afford(
        available,
        estimate,
    ) is expected


@pytest.mark.parametrize(
    "input_tokens,output_tokens",
    [
        (-1, 100),
        (100, -1),
        (1.5, 100),
        (True, 100),
        (100, False),
        (9223372036854775808, 100),
    ],
)
def test_invalid_token_counts(
    input_tokens,
    output_tokens,
):

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_cost(
            PRIMARY,
            input_tokens,
            output_tokens,
        )


def test_inconsistent_provider_usage():

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_actual_usage(
            PRIMARY,
            100,
            50,
            200,
        )


def test_zero_output_limit_rejected():

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_reservation(
            PRIMARY,
            100,
            0,
        )


@pytest.mark.parametrize(
    "price",
    [
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_invalid_provider_pricing(price):

    provider = replace(
        PRIMARY,
        input_cost_per_million=price,
    )

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_cost(
            provider,
            100,
            100,
        )


def test_reservation_rounds_up():

    provider = replace(
        PRIMARY,
        input_cost_per_million=Decimal(
            "0.0000001"
        ),
    )

    cost = budget_calculator.calculate_cost(
        provider=provider,
        input_tokens=1,
        output_tokens=0,
        reservation=True,
    )

    assert cost == Decimal("0.000000000001")


def test_actual_cost_rounding():

    provider = replace(
        PRIMARY,
        input_cost_per_million=Decimal(
            "0.0000001"
        ),
    )

    cost = budget_calculator.calculate_cost(
        provider=provider,
        input_tokens=1,
        output_tokens=0,
    )

    assert cost == Decimal("0")


def test_mock_input_token_estimation():

    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "system",
                "content": "You are helpful",
            },
            {
                "role": "user",
                "content": "Hello Tomato AI",
            },
        ],
    )

    tokens = (
        budget_calculator.estimate_mock_input_tokens(
            request
        )
    )

    assert tokens == 6


def test_negative_spending_rejected():

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_available_budget(
            budget_inr=Decimal("500"),
            token_budget=1000000,
            spent_inr=Decimal("-1"),
            reserved_inr=Decimal("0"),
            used_tokens=0,
            reserved_tokens=0,
        )


def test_token_reservation_overflow():

    with pytest.raises(InvalidUsageError):

        budget_calculator.calculate_reservation(
            PRIMARY,
            9223372036854775807,
            1,
        )