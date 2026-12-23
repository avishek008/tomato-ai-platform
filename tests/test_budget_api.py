from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

from sqlalchemy import select, update

from backend.gateway.budgets.exceptions import (
    BudgetUsageNotFoundError,
)

from backend.gateway.budgets.service import (
    budget_service,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.executor import (
    provider_executor,
)

from backend.shared.models import (
    BudgetReservation,
    TeamBudgetUsage,
)


pytestmark = pytest.mark.anyio


CHAT_URL = "/v1/chat/completions"

TEAM_URL = "/api/eval/team"


CHAT_PAYLOAD = {
    "model": "auto",
    "messages": [
        {
            "role": "user",
            "content": "Testing Tomato AI Gateway",
        }
    ],
    "max_tokens": 10,
    "stream": False,
}


async def create_team_headers(
    client,
    budget_inr=500,
):

    response = await client.post(
        TEAM_URL,
        json={
            "rpm": 60,
            "budget_inr": budget_inr,
        },
    )

    assert response.status_code == 200

    return {
        "Authorization": (
            f"Bearer {response.json()['api_key']}"
        )
    }


async def get_reservations(
    connection,
    request_id,
):

    statement = (
        select(BudgetReservation.__table__)
        .where(
            BudgetReservation.request_id
            == UUID(request_id)
        )
        .order_by(
            BudgetReservation.attempt_number
        )
    )

    result = await connection.execute(statement)

    return result.mappings().all()


async def get_usage(
    connection,
    team_id,
):

    statement = select(
        TeamBudgetUsage.__table__
    ).where(
        TeamBudgetUsage.team_id == team_id
    )

    result = await connection.execute(statement)

    return result.mappings().one()


async def test_budget_request_id(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    request_id = response.headers[
        "X-Tomato-Request-ID"
    ]

    assert UUID(request_id).version == 4


async def test_unique_request_ids(
    authenticated_client,
):

    first = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    second = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 200
    assert second.status_code == 200

    assert (
        first.headers["X-Tomato-Request-ID"]
        != second.headers["X-Tomato-Request-ID"]
    )


async def test_successful_budget_settlement(
    authenticated_client,
    db_connection,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    assert len(reservations) == 1

    reservation = reservations[0]

    assert reservation["status"] == "settled"

    assert reservation["attempt_number"] == 1

    assert reservation["provider"] == "mock-primary"

    assert reservation["model"] == "mock-model"

    assert reservation["settled_at"] is not None


async def test_correct_actual_cost(
    authenticated_client,
    db_connection,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    reservation = reservations[0]

    assert reservation["reserved_inr"] == Decimal(
        "0.000340"
    )

    assert reservation["actual_inr"] == Decimal(
        "0.000220"
    )

    assert reservation["reserved_tokens"] == 14

    assert reservation["prompt_tokens"] == 4

    assert reservation["completion_tokens"] == 6

    assert reservation["total_tokens"] == 10


async def test_unused_budget_released(
    authenticated_client,
    db_connection,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    usage = await get_usage(
        db_connection,
        reservations[0]["team_id"],
    )

    assert usage["spent_inr"] == Decimal(
        "0.000220"
    )

    assert usage["used_tokens"] == 10

    assert usage["reserved_inr"] == Decimal("0")

    assert usage["reserved_tokens"] == 0


async def test_zero_budget_rejected(
    eval_client,
    db_connection,
):

    headers = await create_team_headers(
        eval_client,
        budget_inr=0,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 429

    detail = response.json()["detail"]

    assert detail["type"] == "budget_error"

    assert detail["code"] == "inr_budget_exceeded"

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    assert len(reservations) == 0


async def test_insufficient_inr_rejected(
    eval_client,
):

    headers = await create_team_headers(
        eval_client,
        budget_inr=0.0001,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 429

    assert (
        response.json()["detail"]["code"]
        == "inr_budget_exceeded"
    )


async def test_budget_exhaustion_sequence(
    eval_client,
    db_connection,
):

    headers = await create_team_headers(
        eval_client,
        budget_inr=0.001,
    )

    responses = []

    for _ in range(5):

        response = await eval_client.post(
            CHAT_URL,
            headers=headers,
            json=CHAT_PAYLOAD,
        )

        responses.append(response)

    assert [
        response.status_code
        for response in responses
    ] == [
        200,
        200,
        200,
        200,
        429,
    ]

    assert (
        responses[-1].json()["detail"]["code"]
        == "inr_budget_exceeded"
    )

    first_reservations = await get_reservations(
        db_connection,
        responses[0].headers["X-Tomato-Request-ID"],
    )

    usage = await get_usage(
        db_connection,
        first_reservations[0]["team_id"],
    )

    assert usage["spent_inr"] == Decimal(
        "0.000880"
    )

    assert usage["used_tokens"] == 40

    assert usage["reserved_tokens"] == 0

    assert usage["reserved_inr"] == Decimal("0")

    rejected_reservations = await get_reservations(
        db_connection,
        responses[-1].headers["X-Tomato-Request-ID"],
    )

    assert len(rejected_reservations) == 0


async def test_budget_checked_before_inference(
    eval_client,
    monkeypatch,
):

    headers = await create_team_headers(
        eval_client,
        budget_inr=0,
    )

    primary = provider_registry.get(
        "mock-primary"
    )

    secondary = provider_registry.get(
        "mock-secondary"
    )

    primary_call = AsyncMock()

    secondary_call = AsyncMock()

    monkeypatch.setattr(
        primary,
        "chat_completion",
        primary_call,
    )

    monkeypatch.setattr(
        secondary,
        "chat_completion",
        secondary_call,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 429

    primary_call.assert_not_awaited()

    secondary_call.assert_not_awaited()


async def test_independent_team_budgets(
    eval_client,
):

    exhausted = await create_team_headers(
        eval_client,
        budget_inr=0,
    )

    available = await create_team_headers(
        eval_client,
        budget_inr=500,
    )

    first = await eval_client.post(
        CHAT_URL,
        headers=exhausted,
        json=CHAT_PAYLOAD,
    )

    second = await eval_client.post(
        CHAT_URL,
        headers=available,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 429

    assert second.status_code == 200


async def test_token_budget_exceeded(
    authenticated_client,
    db_connection,
):

    first = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 200

    reservations = await get_reservations(
        db_connection,
        first.headers["X-Tomato-Request-ID"],
    )

    team_id = reservations[0]["team_id"]

    await db_connection.execute(
        update(TeamBudgetUsage)
        .where(
            TeamBudgetUsage.team_id == team_id
        )
        .values(
            used_tokens=1000000,
        )
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 429

    assert (
        response.json()["detail"]["code"]
        == "token_budget_exceeded"
    )


async def test_mock_output_token_limit(
    authenticated_client,
):

    payload = {
        **CHAT_PAYLOAD,
        "max_tokens": 2,
    }

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    assert response.status_code == 200

    result = response.json()

    assert result["usage"]["completion_tokens"] == 2

    assert result["usage"]["total_tokens"] == 6

    assert (
        result["choices"][0]["finish_reason"]
        == "length"
    )


async def test_secondary_provider_pricing(
    authenticated_client,
    db_connection,
):

    payload = {
        **CHAT_PAYLOAD,
        "model": "mock-backup-model",
    }

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    assert response.status_code == 200

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    assert len(reservations) == 1

    reservation = reservations[0]

    assert reservation["provider"] == (
        "mock-secondary"
    )

    assert reservation["actual_inr"] == Decimal(
        "0.000380"
    )

    assert reservation["reserved_inr"] == Decimal(
        "0.000580"
    )


async def test_budget_failure_returns_503(
    authenticated_client,
    monkeypatch,
):

    reserve = AsyncMock(
        side_effect=BudgetUsageNotFoundError(
            "Missing budget usage"
        )
    )

    monkeypatch.setattr(
        budget_service,
        "reserve",
        reserve,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 503

    assert (
        response.json()["detail"]["code"]
        == "budget_service_unavailable"
    )

    reserve.assert_awaited_once()


async def test_settlement_failure_does_not_retry(
    authenticated_client,
    monkeypatch,
):

    provider = provider_registry.get(
        "mock-primary"
    )

    original = provider.chat_completion

    inference = AsyncMock(
        wraps=original,
    )

    monkeypatch.setattr(
        provider,
        "chat_completion",
        inference,
    )

    settlement = AsyncMock(
        side_effect=BudgetUsageNotFoundError(
            "Settlement unavailable"
        )
    )

    monkeypatch.setattr(
        budget_service,
        "settle",
        settlement,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 503

    inference.assert_awaited_once()

    settlement.assert_awaited_once()


async def test_provider_rejection_releases_budget(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    provider = provider_registry.get(
        "mock-primary"
    )

    request = httpx.Request(
        "POST",
        "https://example.test",
    )

    error = httpx.HTTPStatusError(
        "Provider authentication failed",
        request=request,
        response=httpx.Response(
            401,
            request=request,
        ),
    )

    monkeypatch.setattr(
        provider,
        "chat_completion",
        AsyncMock(side_effect=error),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    assert (
        response.headers["X-Tomato-Provider"]
        == "mock-secondary"
    )

    assert (
        response.headers["X-Tomato-Fallback"]
        == "true"
    )

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    assert len(reservations) == 2

    assert reservations[0]["status"] == "released"

    assert reservations[0]["attempt_number"] == 1

    assert reservations[0]["actual_inr"] == Decimal("0")

    assert reservations[1]["status"] == "settled"

    assert reservations[1]["attempt_number"] == 2

    usage = await get_usage(
        db_connection,
        reservations[0]["team_id"],
    )

    assert usage["reserved_inr"] == Decimal("0")

    assert usage["spent_inr"] == Decimal(
        "0.000380"
    )


async def test_timeout_retains_reservations(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    provider = provider_registry.get(
        "mock-primary"
    )

    failed_call = AsyncMock(
        side_effect=TimeoutError(
            "Provider timed out"
        )
    )

    monkeypatch.setattr(
        provider,
        "chat_completion",
        failed_call,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    assert (
        response.headers["X-Tomato-Provider"]
        == "mock-secondary"
    )

    reservations = await get_reservations(
        db_connection,
        response.headers["X-Tomato-Request-ID"],
    )

    attempts = provider_executor.retry.max_retries + 1

    assert failed_call.await_count == attempts

    assert len(reservations) == attempts + 1

    for index, reservation in enumerate(
        reservations[:-1],
        start=1,
    ):

        assert reservation["attempt_number"] == index

        assert reservation["provider"] == "mock-primary"

        assert reservation["status"] == (
            "pending_reconciliation"
        )

        assert reservation["actual_inr"] is None

    assert reservations[-1]["status"] == "settled"

    assert reservations[-1]["provider"] == (
        "mock-secondary"
    )

    usage = await get_usage(
        db_connection,
        reservations[0]["team_id"],
    )

    assert usage["reserved_inr"] == (
        Decimal("0.000340") * attempts
    )

    assert usage["reserved_tokens"] == 14 * attempts

    assert usage["spent_inr"] == Decimal(
        "0.000380"
    )

    assert usage["used_tokens"] == 10