import asyncio

from unittest.mock import AsyncMock

import pytest

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.resilience.circuit_breaker import (
    CircuitBreaker,
    CircuitState,
)

from backend.gateway.resilience.retry import RetryPolicy

from backend.gateway.routing.executor import ProviderExecutor

from backend.gateway.schemas import ChatCompletionRequest


pytestmark = pytest.mark.anyio


PRIMARY = "mock-primary"

BACKUP = "mock-secondary"


@pytest.fixture
def setup_executor(monkeypatch):

    policy = RetryPolicy(
        base_delay=0.001,
    )

    executor = ProviderExecutor(policy)

    now = [100.0]

    breaker = CircuitBreaker(
        clock=lambda: now[0],
    )

    executor.breakers[PRIMARY] = breaker

    primary = AsyncMock(
        return_value="primary response"
    )

    backup = AsyncMock(
        return_value="backup response"
    )

    monkeypatch.setattr(
        provider_registry.get(PRIMARY),
        "chat_completion",
        primary,
    )

    monkeypatch.setattr(
        provider_registry.get(BACKUP),
        "chat_completion",
        backup,
    )

    return executor, breaker, primary, backup, now


async def send(executor, failed=None):

    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello",
            }
        ],
    )

    return await executor.execute(
        request,
        "cheapest",
        failed,
    )


async def test_retry_recovers(setup_executor):

    executor, breaker, primary, backup, _ = setup_executor

    primary.side_effect = [
        TimeoutError(),
        "recovered",
    ]

    result = await send(executor)

    assert result == (
        "recovered",
        PRIMARY,
        False,
    )

    assert primary.await_count == 2

    backup.assert_not_awaited()

    assert breaker.failure_count == 0


async def test_open_skip_then_recover(setup_executor):

    executor, breaker, primary, backup, now = setup_executor

    primary.side_effect = TimeoutError()

    for i in range(3):

        result = await send(executor)

        assert result[1] == BACKUP

        assert breaker.failure_count == i + 1

    assert breaker.state == CircuitState.OPEN

    assert primary.await_count == 9

    result = await send(executor)

    assert result[1] == BACKUP

    assert primary.await_count == 9

    # Simulate the cooldown expiring
    now[0] += 31

    primary.side_effect = None

    result = await send(executor)

    assert result[1] == PRIMARY

    assert breaker.state == CircuitState.CLOSED


async def test_only_one_live_probe(setup_executor):

    executor, breaker, primary, backup, now = setup_executor

    for _ in range(3):

        breaker.record_failure(
            breaker.acquire()
        )

    now[0] += 31

    started = asyncio.Event()

    release = asyncio.Event()

    async def probe(request):

        started.set()

        await release.wait()

        return "recovered"

    primary.side_effect = probe

    task = asyncio.create_task(
        send(executor)
    )

    try:

        await asyncio.wait_for(
            started.wait(),
            timeout=1,
        )

        result = await send(executor)

        assert result[1] == BACKUP

        assert primary.await_count == 1

    finally:

        release.set()

        result = await task

    assert result[1] == PRIMARY

    assert breaker.state == CircuitState.CLOSED


async def test_slow_primary_leaves_time_for_backup(
    setup_executor,
):

    executor, breaker, primary, backup, _ = setup_executor

    executor.retry = RetryPolicy(
        total_timeout=0.4,
        attempt_timeout=1,
    )

    async def stalled(request):

        await asyncio.sleep(2)

    primary.side_effect = stalled

    result = await asyncio.wait_for(
        send(executor),
        timeout=1,
    )

    assert result[1:] == (
        BACKUP,
        True,
    )

    assert primary.await_count == 1


async def test_chaos_does_not_trip_breaker(
    setup_executor,
):

    executor, breaker, primary, backup, _ = setup_executor

    for _ in range(4):

        result = await send(
            executor,
            PRIMARY,
        )

        assert result[1] == BACKUP

    primary.assert_not_awaited()

    assert breaker.failure_count == 0

    result = await send(executor)

    assert result[1] == PRIMARY