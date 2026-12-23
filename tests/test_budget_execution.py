import asyncio

from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest

from backend.gateway.auth import TenantContext

from backend.gateway.budgets.execution import (
    RequestBudget,
)

from backend.gateway.budgets.service import (
    BudgetService,
)

from backend.gateway.budgets.exceptions import (
    InsufficientINRBudgetError,
    InsufficientTokenBudgetError,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
    ProviderMetadata,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


@pytest.fixture
def tenant():

    return TenantContext(
        team_id=uuid4(),
        team_name="budget-test-team",
        api_key_id=uuid4(),
        rpm=60,
        budget_inr=Decimal("500"),
        token_budget=1000000,
        routing_policy="cheapest",
        blocked_topics=(),
    )


@pytest.fixture
def service():

    mock = AsyncMock(spec=BudgetService)

    mock.reserve.return_value = uuid4()

    return mock


@pytest.fixture
def budget(tenant, service):

    return RequestBudget(
        session=AsyncMock(),
        tenant=tenant,
        service=service,
    )


@pytest.fixture
def chat_request():

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Testing Tomato AI Gateway",
            }
        ],
        max_tokens=100,
    )


@pytest.fixture
def completion():

    return ChatCompletionResponse.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1700000000,
            "model": "mock-model",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "Test response",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 4,
                "completion_tokens": 2,
                "total_tokens": 6,
            },
        }
    )


def test_request_id_generated(budget):

    assert isinstance(
        budget.request_id,
        UUID,
    )


def test_unique_request_ids(tenant, service):

    first = RequestBudget(
        AsyncMock(),
        tenant,
        service,
    )

    second = RequestBudget(
        AsyncMock(),
        tenant,
        service,
    )

    assert first.request_id != second.request_id


def test_initial_attempt_number(budget):

    assert budget.attempt_number == 0


def test_mock_token_estimation(
    budget,
    chat_request,
):

    provider = PROVIDER_METADATA["mock-primary"]

    result = budget.estimate_input_tokens(
        chat_request,
        provider,
    )

    assert result == 4


def test_live_token_estimation(
    budget,
    chat_request,
):

    provider = ProviderMetadata(
        name="groq",
        model="openai/gpt-oss-20b",
        input_cost_per_million=Decimal("15.3"),
        output_cost_per_million=Decimal("32.4"),
        latency_ms=100,
        quality_score=90,
    )

    result = budget.estimate_input_tokens(
        chat_request,
        provider,
    )

    assert result == 185


def test_unicode_token_estimation(budget):

    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "नमस्ते दुनिया",
            }
        ],
    )

    provider = ProviderMetadata(
        name="gemini",
        model="gemini-3.1-flash-lite",
        input_cost_per_million=Decimal("22.5"),
        output_cost_per_million=Decimal("135"),
        latency_ms=100,
        quality_score=95,
    )

    result = budget.estimate_input_tokens(
        request,
        provider,
    )

    expected = (
        len("नमस्ते दुनिया".encode("utf-8"))
        + 32
        + 128
    )

    assert result == expected


@pytest.mark.anyio
async def test_reservation_created(
    budget,
    service,
    chat_request,
):

    provider = PROVIDER_METADATA["mock-primary"]

    result = await budget.reserve(
        provider,
        chat_request,
    )

    assert result == service.reserve.return_value

    service.reserve.assert_awaited_once()

    kwargs = service.reserve.await_args.kwargs

    assert kwargs["team_id"] == budget.tenant.team_id

    assert (
        kwargs["api_key_id"]
        == budget.tenant.api_key_id
    )

    assert kwargs["input_tokens"] == 4

    assert kwargs["max_output_tokens"] == 100

    assert kwargs["attempt_number"] == 1


@pytest.mark.anyio
async def test_attempt_number_increment(
    budget,
    service,
    chat_request,
):

    primary = PROVIDER_METADATA["mock-primary"]

    secondary = PROVIDER_METADATA["mock-secondary"]

    await budget.reserve(primary, chat_request)

    await budget.reserve(primary, chat_request)

    await budget.reserve(secondary, chat_request)

    assert budget.attempt_number == 3

    calls = service.reserve.await_args_list

    assert [
        call.kwargs["attempt_number"]
        for call in calls
    ] == [1, 2, 3]

    assert all(
        call.kwargs["request_id"] == budget.request_id
        for call in calls
    )


@pytest.mark.anyio
async def test_actual_usage_settlement(
    budget,
    service,
    completion,
):

    reservation_id = uuid4()

    await budget.settle(
        reservation_id,
        completion,
    )

    service.settle.assert_awaited_once_with(
        budget.session,
        team_id=budget.tenant.team_id,
        reservation_id=reservation_id,
        prompt_tokens=4,
        completion_tokens=2,
        total_tokens=6,
    )


@pytest.mark.anyio
async def test_release_reservation(
    budget,
    service,
):

    reservation_id = uuid4()

    await budget.release(reservation_id)

    service.release.assert_awaited_once_with(
        budget.session,
        team_id=budget.tenant.team_id,
        reservation_id=reservation_id,
    )


@pytest.mark.anyio
async def test_pending_reconciliation(
    budget,
    service,
):

    reservation_id = uuid4()

    await budget.mark_pending(reservation_id)

    service.mark_pending_reconciliation.assert_awaited_once_with(
        budget.session,
        team_id=budget.tenant.team_id,
        reservation_id=reservation_id,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status",
    [400, 401, 403, 404, 422, 429],
)
async def test_rejected_request_releases_budget(
    budget,
    service,
    status,
):

    request = httpx.Request(
        "POST",
        "https://example.test",
    )

    response = httpx.Response(
        status,
        request=request,
    )

    error = httpx.HTTPStatusError(
        "Provider rejected request",
        request=request,
        response=response,
    )

    await budget.handle_failure(
        uuid4(),
        error,
    )

    service.release.assert_awaited_once()

    service.mark_pending_reconciliation.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status",
    [500, 502, 503, 504],
)
async def test_server_error_retains_budget(
    budget,
    service,
    status,
):

    request = httpx.Request(
        "POST",
        "https://example.test",
    )

    response = httpx.Response(
        status,
        request=request,
    )

    error = httpx.HTTPStatusError(
        "Provider failure",
        request=request,
        response=response,
    )

    await budget.handle_failure(
        uuid4(),
        error,
    )

    service.mark_pending_reconciliation.assert_awaited_once()

    service.release.assert_not_awaited()


@pytest.mark.anyio
async def test_timeout_retains_budget(
    budget,
    service,
):

    await budget.handle_failure(
        uuid4(),
        TimeoutError(),
    )

    service.mark_pending_reconciliation.assert_awaited_once()

    service.release.assert_not_awaited()


@pytest.mark.anyio
async def test_cancelled_request_retains_budget(
    budget,
    service,
):

    await budget.handle_failure(
        uuid4(),
        asyncio.CancelledError(),
    )

    service.mark_pending_reconciliation.assert_awaited_once()

    service.release.assert_not_awaited()


@pytest.mark.anyio
async def test_insufficient_inr_propagates(
    budget,
    service,
    chat_request,
):

    service.reserve.side_effect = (
        InsufficientINRBudgetError(
            "Insufficient INR"
        )
    )

    with pytest.raises(InsufficientINRBudgetError):

        await budget.reserve(
            PROVIDER_METADATA["mock-primary"],
            chat_request,
        )


@pytest.mark.anyio
async def test_insufficient_tokens_propagates(
    budget,
    service,
    chat_request,
):

    service.reserve.side_effect = (
        InsufficientTokenBudgetError(
            "Insufficient tokens"
        )
    )

    with pytest.raises(InsufficientTokenBudgetError):

        await budget.reserve(
            PROVIDER_METADATA["mock-primary"],
            chat_request,
        )