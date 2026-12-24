import asyncio

from types import SimpleNamespace

from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from backend.gateway.budgets.exceptions import (
    InsufficientINRBudgetError,
)

from backend.gateway.providers.mock_provider import (
    MockProvider,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.executor import (
    provider_executor,
    ProvidersUnavailableError,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)

from backend.gateway.streaming.executor import (
    StreamingExecutor,
    StreamingExecutionError,
)


pytestmark = pytest.mark.anyio


@pytest.fixture
def executor():

    return StreamingExecutor(
        provider_executor
    )


@pytest.fixture
def budget():

    return SimpleNamespace(
        session=AsyncMock(),
        tenant=SimpleNamespace(
            team_id=uuid4(),
        ),
        reserve=AsyncMock(
            side_effect=lambda **kwargs: uuid4()
        ),
        release=AsyncMock(),
        mark_pending=AsyncMock(),
        handle_failure=AsyncMock(),
        service=SimpleNamespace(
            settle=AsyncMock(),
        ),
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
        stream=True,
        max_tokens=100,
    )


@pytest.fixture(autouse=True)
def fast_mock_streaming(monkeypatch):

    for name in (
        "mock-primary",
        "mock-secondary",
    ):

        provider = provider_registry.get(name)

        monkeypatch.setattr(
            provider,
            "stream_delay",
            0,
        )


async def collect(
    executor,
    request,
    budget,
    failed_provider=None,
):

    return [
        item
        async for item in executor.execute(
            request=request,
            policy="cheapest",
            budget=budget,
            failed_provider=failed_provider,
        )
    ]


async def failing_stream(request):

    raise TimeoutError(
        "Simulated timeout"
    )

    yield


async def test_successful_stream(
    executor,
    chat_request,
    budget,
):

    chunks = await collect(
        executor,
        chat_request,
        budget,
    )

    assert len(chunks) > 3

    assert all(
        name == "mock-primary"
        for _, name, _ in chunks
    )


async def test_normal_stream_no_fallback(
    executor,
    chat_request,
    budget,
):

    chunks = await collect(
        executor,
        chat_request,
        budget,
    )

    assert all(
        fallback is False
        for _, _, fallback in chunks
    )


async def test_stream_reserves_once(
    executor,
    chat_request,
    budget,
):

    await collect(
        executor,
        chat_request,
        budget,
    )

    budget.reserve.assert_awaited_once()


async def test_successful_stream_settlement(
    executor,
    chat_request,
    budget,
):

    await collect(
        executor,
        chat_request,
        budget,
    )

    budget.service.settle.assert_awaited_once()

    kwargs = budget.service.settle.await_args.kwargs

    assert kwargs["prompt_tokens"] == 4

    assert kwargs["completion_tokens"] == 6

    assert kwargs["total_tokens"] == 10


async def test_success_does_not_mark_pending(
    executor,
    chat_request,
    budget,
):

    await collect(
        executor,
        chat_request,
        budget,
    )

    budget.mark_pending.assert_not_awaited()

    budget.release.assert_not_awaited()


async def test_final_usage_chunk(
    executor,
    chat_request,
    budget,
):

    chunks = await collect(
        executor,
        chat_request,
        budget,
    )

    final, _, _ = chunks[-1]

    assert final.choices == []

    assert final.usage.total_tokens == 10


async def test_chaos_streaming_fallback(
    executor,
    chat_request,
    budget,
):

    chunks = await collect(
        executor,
        chat_request,
        budget,
        failed_provider="mock-primary",
    )

    assert all(
        name == "mock-secondary"
        for _, name, _ in chunks
    )

    assert all(
        fallback is True
        for _, _, fallback in chunks
    )

    budget.reserve.assert_awaited_once()

    metadata = budget.reserve.await_args.kwargs[
        "provider"
    ]

    assert metadata.name == "mock-secondary"


async def test_timeout_before_first_chunk(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        failing_stream,
    )

    chunks = await collect(
        executor,
        chat_request,
        budget,
    )

    assert chunks[0][1] == "mock-secondary"

    attempts = (
        provider_executor.retry.max_retries + 1
    )

    assert (
        budget.handle_failure.await_count
        == attempts
    )

    assert (
        budget.reserve.await_count
        == attempts + 1
    )

    budget.service.settle.assert_awaited_once()


async def test_no_fallback_after_stream_started(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    async def interrupted(request):

        source = MockProvider(
            stream_delay=0
        ).stream_chat_completion(request)

        try:

            yield await anext(source)

            yield await anext(source)

            raise TimeoutError(
                "Midstream interruption"
            )

        finally:

            await source.aclose()

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        interrupted,
    )

    received = []

    with pytest.raises(
        StreamingExecutionError
    ):

        async for item in executor.execute(
            request=chat_request,
            policy="cheapest",
            budget=budget,
        ):

            received.append(item)

    assert len(received) == 2

    assert all(
        name == "mock-primary"
        for _, name, _ in received
    )

    budget.reserve.assert_awaited_once()

    budget.mark_pending.assert_awaited_once()

    budget.service.settle.assert_not_awaited()


async def test_client_disconnect(
    executor,
    chat_request,
    budget,
):

    stream = executor.execute(
        request=chat_request,
        policy="cheapest",
        budget=budget,
    )

    await anext(stream)

    await stream.aclose()

    budget.mark_pending.assert_awaited_once()

    budget.service.settle.assert_not_awaited()


async def test_budget_rejection(
    executor,
    chat_request,
    budget,
):

    budget.reserve.side_effect = (
        InsufficientINRBudgetError(
            "Budget exhausted"
        )
    )

    with pytest.raises(
        InsufficientINRBudgetError
    ):

        await collect(
            executor,
            chat_request,
            budget,
        )

    budget.reserve.assert_awaited_once()

    budget.service.settle.assert_not_awaited()


async def test_all_streaming_providers_fail(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    for name in (
        "mock-primary",
        "mock-secondary",
    ):

        monkeypatch.setattr(
            provider_registry.get(name),
            "stream_chat_completion",
            failing_stream,
        )

    with pytest.raises(
        ProvidersUnavailableError
    ):

        await collect(
            executor,
            chat_request,
            budget,
        )

    budget.service.settle.assert_not_awaited()


async def test_non_streaming_request_rejected(
    executor,
    chat_request,
    budget,
):

    request = chat_request.model_copy(
        update={"stream": False}
    )

    with pytest.raises(ValueError):

        await collect(
            executor,
            request,
            budget,
        )

    budget.reserve.assert_not_awaited()


async def test_settlement_error_does_not_retry(
    executor,
    chat_request,
    budget,
):

    budget.service.settle.side_effect = (
        RuntimeError("Accounting failure")
    )

    with pytest.raises(
        RuntimeError,
        match="Accounting failure",
    ):

        await collect(
            executor,
            chat_request,
            budget,
        )

    budget.reserve.assert_awaited_once()

    budget.service.settle.assert_awaited_once()


async def test_missing_usage_marks_pending(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    async def missing_usage(request):

        mock = MockProvider(
            stream_delay=0
        )

        async for chunk in (
            mock.stream_chat_completion(request)
        ):

            if chunk.usage is None:

                yield chunk

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        missing_usage,
    )

    with pytest.raises(
        StreamingExecutionError
    ):

        await collect(
            executor,
            chat_request,
            budget,
        )

    budget.mark_pending.assert_awaited_once()

    budget.service.settle.assert_not_awaited()


async def test_provider_authentication_fallback(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    async def unauthorized(request):

        upstream_request = httpx.Request(
            "POST",
            "https://example.test",
        )

        raise httpx.HTTPStatusError(
            "Unauthorized",
            request=upstream_request,
            response=httpx.Response(
                401,
                request=upstream_request,
            ),
        )

        yield

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        unauthorized,
    )

    chunks = await collect(
        executor,
        chat_request,
        budget,
    )

    assert chunks[0][1] == "mock-secondary"

    budget.handle_failure.assert_awaited_once()

    assert budget.reserve.await_count == 2


async def test_task_cancellation(
    executor,
    chat_request,
    budget,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    started = asyncio.Event()

    async def slow_stream(request):

        started.set()

        await asyncio.sleep(30)

        yield

    monkeypatch.setattr(
        primary,
        "stream_chat_completion",
        slow_stream,
    )

    task = asyncio.create_task(
        collect(
            executor,
            chat_request,
            budget,
        )
    )

    await asyncio.wait_for(
        started.wait(),
        timeout=2,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):

        await task

    budget.mark_pending.assert_awaited_once()

    budget.service.settle.assert_not_awaited()