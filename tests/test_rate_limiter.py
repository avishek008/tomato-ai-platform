import asyncio
from uuid import uuid4

import pytest

from backend.gateway.limits.rate_limiter import (
    SlidingWindowRateLimiter,
)


pytestmark = pytest.mark.anyio


async def test_first_request_allowed(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    result = await limiter.check(
        api_key_id=uuid4(),
        limit=5,
    )

    assert result.allowed is True
    assert result.limit == 5
    assert result.remaining == 4
    assert result.retry_after == 0


async def test_remaining_requests_decrease(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    api_key_id = uuid4()

    first = await limiter.check(api_key_id, 3)
    second = await limiter.check(api_key_id, 3)
    third = await limiter.check(api_key_id, 3)

    assert first.remaining == 2
    assert second.remaining == 1
    assert third.remaining == 0


async def test_limit_exceeded(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    api_key_id = uuid4()

    await limiter.check(api_key_id, 2)
    await limiter.check(api_key_id, 2)

    result = await limiter.check(api_key_id, 2)

    assert result.allowed is False
    assert result.remaining == 0
    assert 1 <= result.retry_after <= 60


async def test_zero_rpm_blocks_requests(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    result = await limiter.check(
        api_key_id=uuid4(),
        limit=0,
    )

    assert result.allowed is False
    assert result.remaining == 0
    assert result.retry_after == 0


async def test_negative_limit_rejected(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    with pytest.raises(ValueError):
        await limiter.check(uuid4(), -1)


async def test_invalid_window_rejected(test_redis):

    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(
            test_redis,
            window_seconds=0,
        )


async def test_api_key_isolation(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    first_key = uuid4()
    second_key = uuid4()

    first = await limiter.check(first_key, 1)
    blocked = await limiter.check(first_key, 1)
    independent = await limiter.check(second_key, 1)

    assert first.allowed is True
    assert blocked.allowed is False
    assert independent.allowed is True


async def test_window_expiration(test_redis):

    limiter = SlidingWindowRateLimiter(
        test_redis,
        window_seconds=1,
    )

    api_key_id = uuid4()

    first = await limiter.check(api_key_id, 1)
    second = await limiter.check(api_key_id, 1)

    assert first.allowed is True
    assert second.allowed is False

    await asyncio.sleep(1.1)

    third = await limiter.check(api_key_id, 1)

    assert third.allowed is True


async def test_rejected_requests_not_recorded(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    api_key_id = uuid4()

    for _ in range(5):
        await limiter.check(api_key_id, 2)

    key = limiter.build_key(api_key_id)

    count = await test_redis.zcard(key)

    assert count == 2


async def test_redis_key_has_expiration(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    api_key_id = uuid4()

    await limiter.check(api_key_id, 5)

    key = limiter.build_key(api_key_id)

    ttl = await test_redis.pttl(key)

    assert 0 < ttl <= 60000


async def test_concurrent_requests(test_redis):

    limiter = SlidingWindowRateLimiter(test_redis)

    api_key_id = uuid4()

    results = await asyncio.gather(
        *[
            limiter.check(api_key_id, 3)
            for _ in range(10)
        ]
    )

    allowed = sum(
        result.allowed for result in results
    )

    assert allowed == 3
    assert len(results) - allowed == 7


async def test_multiple_limiter_instances(test_redis):

    first_limiter = SlidingWindowRateLimiter(
        test_redis
    )

    second_limiter = SlidingWindowRateLimiter(
        test_redis
    )

    api_key_id = uuid4()

    first = await first_limiter.check(
        api_key_id,
        1,
    )

    second = await second_limiter.check(
        api_key_id,
        1,
    )

    assert first.allowed is True
    assert second.allowed is False