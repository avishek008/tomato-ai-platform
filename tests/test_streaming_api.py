import json

from decimal import Decimal

from unittest.mock import AsyncMock

from uuid import UUID

import pytest

from sqlalchemy import select

from backend.gateway.budgets.exceptions import (
    BudgetUsageNotFoundError,
)

from backend.gateway.budgets.service import (
    budget_service,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.shared.config import get_settings

from backend.shared.models import (
    BudgetReservation,
    TeamBudgetUsage,
)


pytestmark = pytest.mark.anyio


CHAT_URL = "/v1/chat/completions"


def make_payload():

    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Testing Tomato AI Gateway",
            }
        ],
        "max_tokens": 10,
        "stream": True,
    }


def parse_events(response):

    events = []

    for line in response.text.splitlines():

        if not line.startswith("data: "):
            continue

        data = line[6:]

        if data == "[DONE]":

            events.append("[DONE]")

        else:

            events.append(
                json.loads(data)
            )

    return events


def extract_content(events):

    content = []

    for event in events:

        if not isinstance(event, dict):
            continue

        for choice in event.get("choices", []):

            delta = choice.get("delta", {})

            text = delta.get("content")

            if text:

                content.append(text)

    return "".join(content)


async def get_reservations(
    connection,
    response,
):

    request_id = UUID(
        response.headers["X-Tomato-Request-ID"]
    )

    statement = (
        select(BudgetReservation.__table__)
        .where(
            BudgetReservation.request_id
            == request_id
        )
        .order_by(
            BudgetReservation.attempt_number
        )
    )

    result = await connection.execute(
        statement
    )

    return result.mappings().all()


async def create_headers(
    client,
    *,
    rpm=60,
    budget_inr=500,
):

    response = await client.post(
        "/api/eval/team",
        json={
            "rpm": rpm,
            "budget_inr": budget_inr,
        },
    )

    assert response.status_code == 200

    return {
        "Authorization": (
            f"Bearer {response.json()['api_key']}"
        )
    }


async def test_streaming_http_success(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "content-type"
    ].startswith(
        "text/event-stream"
    )


async def test_streaming_content(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert extract_content(events) == (
        "Mock response: Testing Tomato AI Gateway"
    )


async def test_streaming_initial_role(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert (
        events[0]["choices"][0]["delta"]["role"]
        == "assistant"
    )


async def test_streaming_done_once(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert events.count("[DONE]") == 1

    assert events[-1] == "[DONE]"


async def test_streaming_usage(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    usage_events = [
        event
        for event in events
        if isinstance(event, dict)
        and event.get("usage") is not None
    ]

    assert len(usage_events) == 1

    assert usage_events[0]["usage"] == {
        "prompt_tokens": 4,
        "completion_tokens": 6,
        "total_tokens": 10,
    }


async def test_streaming_finish_reason(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert (
        events[-3]["choices"][0]["finish_reason"]
        == "stop"
    )


async def test_streaming_provider_headers(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-primary"

    assert response.headers[
        "X-Tomato-Fallback"
    ] == "false"

    assert UUID(
        response.headers["X-Tomato-Request-ID"]
    ).version == 4


async def test_streaming_rate_limit_headers(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.headers[
        "X-RateLimit-Limit"
    ] == "60"

    assert response.headers[
        "X-RateLimit-Remaining"
    ] == "59"


async def test_streaming_buffering_disabled(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.headers[
        "X-Accel-Buffering"
    ] == "no"

    assert "no-cache" in response.headers[
        "Cache-Control"
    ]


async def test_streaming_authentication_required(
    eval_client,
):

    response = await eval_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 401


async def test_streaming_zero_budget(
    eval_client,
    db_connection,
):

    headers = await create_headers(
        eval_client,
        budget_inr=0,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=make_payload(),
    )

    assert response.status_code == 429

    assert response.json()["detail"]["code"] == (
        "inr_budget_exceeded"
    )

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 0


async def test_streaming_rate_limit_exceeded(
    eval_client,
):

    headers = await create_headers(
        eval_client,
        rpm=1,
    )

    first = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=make_payload(),
    )

    second = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=make_payload(),
    )

    assert first.status_code == 200

    assert second.status_code == 429

    assert second.json()["detail"]["code"] == (
        "rate_limit_exceeded"
    )


async def test_streaming_budget_settlement(
    authenticated_client,
    db_connection,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 1

    reservation = reservations[0]

    assert reservation["status"] == "settled"

    assert reservation["actual_inr"] == Decimal(
        "0.000220"
    )

    assert reservation["total_tokens"] == 10

    statement = select(
        TeamBudgetUsage.__table__
    ).where(
        TeamBudgetUsage.team_id
        == reservation["team_id"]
    )

    result = await db_connection.execute(
        statement
    )

    usage = result.mappings().one()

    assert usage["reserved_inr"] == Decimal("0")

    assert usage["reserved_tokens"] == 0

    assert usage["spent_inr"] == Decimal(
        "0.000220"
    )

    assert usage["used_tokens"] == 10


async def test_streaming_chaos_fallback(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    monkeypatch.setattr(
        get_settings(),
        "eval_enabled",
        True,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        headers={
            "X-Tomato-Chaos": (
                "fail-provider=mock-primary"
            )
        },
        json=make_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-secondary"

    assert response.headers[
        "X-Tomato-Fallback"
    ] == "true"

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 1

    assert reservations[0]["provider"] == (
        "mock-secondary"
    )

    assert reservations[0]["actual_inr"] == Decimal(
        "0.000380"
    )


async def test_streaming_output_limit(
    authenticated_client,
):

    payload = make_payload()

    payload["max_tokens"] = 2

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    events = parse_events(response)

    assert extract_content(events) == (
        "Mock response:"
    )

    assert (
        events[-3]["choices"][0]["finish_reason"]
        == "length"
    )

    assert (
        events[-2]["usage"]["completion_tokens"]
        == 2
    )


async def test_streaming_unicode(
    authenticated_client,
):

    payload = make_payload()

    payload["messages"][0]["content"] = (
        "नमस्ते दुनिया 🍅"
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    events = parse_events(response)

    assert extract_content(events) == (
        "Mock response: नमस्ते दुनिया 🍅"
    )


async def test_streaming_all_providers_unavailable(
    authenticated_client,
    monkeypatch,
):

    async def fail(request):

        raise TimeoutError(
            "Simulated provider timeout"
        )

        yield

    for name in (
        "mock-primary",
        "mock-secondary",
    ):

        monkeypatch.setattr(
            provider_registry.get(name),
            "stream_chat_completion",
            fail,
        )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 503


async def test_streaming_midstream_failure(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    original = primary.stream_chat_completion

    async def interrupted(request):

        source = original(request)

        try:

            yield await anext(source)

            yield await anext(source)

            raise TimeoutError(
                "Simulated stream interruption"
            )

        finally:

            await source.aclose()

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        interrupted,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    events = parse_events(response)

    assert events[-1]["error"]["code"] == (
        "stream_interrupted"
    )

    assert "[DONE]" not in events

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 1

    assert reservations[0]["status"] == (
        "pending_reconciliation"
    )


async def test_streaming_settlement_failure(
    authenticated_client,
    monkeypatch,
):

    settlement = AsyncMock(
        side_effect=BudgetUsageNotFoundError(
            "Accounting unavailable"
        )
    )

    monkeypatch.setattr(
        budget_service,
        "settle",
        settlement,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    events = parse_events(response)

    assert events[-1]["error"]["code"] == (
        "budget_service_unavailable"
    )

    assert "[DONE]" not in events

    settlement.assert_awaited_once()