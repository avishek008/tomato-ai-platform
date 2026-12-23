from unittest.mock import AsyncMock

import pytest

from redis.exceptions import (
    ConnectionError as RedisConnectionError,
)

from backend.gateway.limits.rate_limiter import (
    SlidingWindowRateLimiter,
)

from backend.gateway.routing.executor import (
    provider_executor,
)


pytestmark = pytest.mark.anyio


CHAT_URL = "/v1/chat/completions"

TEAM_URL = "/api/eval/team"


CHAT_PAYLOAD = {
    "model": "auto",
    "messages": [
        {
            "role": "user",
            "content": "Testing rate limiting",
        }
    ],
    "stream": False,
}


async def create_team_headers(client, rpm=3):

    response = await client.post(
        TEAM_URL,
        json={
            "rpm": rpm,
            "budget_inr": 500,
        },
    )

    assert response.status_code == 200

    api_key = response.json()["api_key"]

    return {
        "Authorization": f"Bearer {api_key}"
    }


async def test_rate_limit_headers(eval_client):

    headers = await create_team_headers(
        eval_client,
        rpm=5,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 200

    assert response.headers[
        "x-ratelimit-limit"
    ] == "5"

    assert response.headers[
        "x-ratelimit-remaining"
    ] == "4"


async def test_remaining_decreases(eval_client):

    headers = await create_team_headers(
        eval_client,
        rpm=3,
    )

    for expected in [2, 1, 0]:

        response = await eval_client.post(
            CHAT_URL,
            headers=headers,
            json=CHAT_PAYLOAD,
        )

        assert response.status_code == 200

        assert int(
            response.headers["x-ratelimit-remaining"]
        ) == expected


async def test_rate_limit_exceeded(eval_client):

    headers = await create_team_headers(
        eval_client,
        rpm=2,
    )

    for _ in range(2):

        response = await eval_client.post(
            CHAT_URL,
            headers=headers,
            json=CHAT_PAYLOAD,
        )

        assert response.status_code == 200

    blocked = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert blocked.status_code == 429

    assert blocked.json()["detail"]["code"] == (
        "rate_limit_exceeded"
    )

    assert blocked.headers[
        "x-ratelimit-remaining"
    ] == "0"


async def test_retry_after_header(eval_client):

    headers = await create_team_headers(
        eval_client,
        rpm=1,
    )

    first = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 200

    blocked = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert blocked.status_code == 429

    retry_after = int(
        blocked.headers["retry-after"]
    )

    assert 1 <= retry_after <= 60


async def test_zero_rpm_rejected(eval_client):

    headers = await create_team_headers(
        eval_client,
        rpm=0,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 429

    assert response.headers[
        "x-ratelimit-limit"
    ] == "0"

    assert "retry-after" not in response.headers


async def test_independent_team_limits(eval_client):

    first_headers = await create_team_headers(
        eval_client,
        rpm=1,
    )

    second_headers = await create_team_headers(
        eval_client,
        rpm=1,
    )

    first = await eval_client.post(
        CHAT_URL,
        headers=first_headers,
        json=CHAT_PAYLOAD,
    )

    blocked = await eval_client.post(
        CHAT_URL,
        headers=first_headers,
        json=CHAT_PAYLOAD,
    )

    independent = await eval_client.post(
        CHAT_URL,
        headers=second_headers,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 200
    assert blocked.status_code == 429
    assert independent.status_code == 200


async def test_rate_limit_before_provider(
    eval_client,
    monkeypatch,
):

    headers = await create_team_headers(
        eval_client,
        rpm=1,
    )

    first = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert first.status_code == 200

    executor_mock = AsyncMock()

    monkeypatch.setattr(
        provider_executor,
        "execute",
        executor_mock,
    )

    blocked = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert blocked.status_code == 429

    executor_mock.assert_not_awaited()


async def test_invalid_request_preserves_allowance(
    eval_client,
):

    headers = await create_team_headers(
        eval_client,
        rpm=1,
    )

    invalid = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json={
            "model": "auto",
            "messages": [],
        },
    )

    assert invalid.status_code == 422

    valid = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert valid.status_code == 200


async def test_unauthenticated_request_skips_limiter(
    eval_client,
    monkeypatch,
):

    limiter_mock = AsyncMock()

    monkeypatch.setattr(
        SlidingWindowRateLimiter,
        "check",
        limiter_mock,
    )

    response = await eval_client.post(
        CHAT_URL,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 401

    limiter_mock.assert_not_awaited()


async def test_redis_unavailable_returns_503(
    eval_client,
    monkeypatch,
):

    headers = await create_team_headers(
        eval_client,
        rpm=5,
    )

    limiter_mock = AsyncMock(
        side_effect=RedisConnectionError(
            "Redis unavailable"
        )
    )

    executor_mock = AsyncMock()

    monkeypatch.setattr(
        SlidingWindowRateLimiter,
        "check",
        limiter_mock,
    )

    monkeypatch.setattr(
        provider_executor,
        "execute",
        executor_mock,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 503

    assert response.json()["detail"]["code"] == (
        "rate_limiter_unavailable"
    )

    assert response.headers["retry-after"] == "2"

    executor_mock.assert_not_awaited()


async def test_redis_timeout_returns_503(
    eval_client,
    monkeypatch,
):

    headers = await create_team_headers(
        eval_client,
        rpm=5,
    )

    limiter_mock = AsyncMock(
        side_effect=TimeoutError()
    )

    monkeypatch.setattr(
        SlidingWindowRateLimiter,
        "check",
        limiter_mock,
    )

    response = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert response.status_code == 503

    assert response.json()["detail"]["code"] == (
        "rate_limiter_unavailable"
    )


async def test_fallback_consumes_one_request(
    eval_client,
    monkeypatch,
):

    from backend.shared.config import get_settings

    monkeypatch.setattr(
        get_settings(),
        "eval_enabled",
        True,
    )

    headers = await create_team_headers(
        eval_client,
        rpm=2,
    )

    chaos_headers = {
        **headers,
        "X-Tomato-Chaos": (
            "fail-provider=mock-primary"
        ),
    }

    fallback = await eval_client.post(
        CHAT_URL,
        headers=chaos_headers,
        json=CHAT_PAYLOAD,
    )

    assert fallback.status_code == 200

    assert fallback.headers[
        "x-tomato-fallback"
    ] == "true"

    assert fallback.headers[
        "x-ratelimit-remaining"
    ] == "1"

    second = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert second.status_code == 200

    assert second.headers[
        "x-ratelimit-remaining"
    ] == "0"

    third = await eval_client.post(
        CHAT_URL,
        headers=headers,
        json=CHAT_PAYLOAD,
    )

    assert third.status_code == 429