import asyncio

from fastapi import HTTPException, Response
from redis.asyncio import Redis
from redis.exceptions import RedisError

from backend.gateway.auth import TenantContext

from backend.gateway.limits.rate_limiter import (
    RateLimitResult,
    SlidingWindowRateLimiter,
)


async def enforce_rate_limit(
    tenant: TenantContext,
    redis: Redis,
    response: Response,
) -> RateLimitResult:
    """Enforce the authenticated API key's RPM limit."""

    limiter = SlidingWindowRateLimiter(
        redis=redis,
        window_seconds=60,
    )

    try:
        async with asyncio.timeout(2):

            result = await limiter.check(
                api_key_id=tenant.api_key_id,
                limit=tenant.rpm,
            )

    except (RedisError, TimeoutError):

        raise HTTPException(
            status_code=503,
            detail={
                "message": (
                    "Rate limiting service is unavailable"
                ),
                "type": "service_unavailable",
                "code": "rate_limiter_unavailable",
            },
            headers={
                "Retry-After": "2",
            },
        ) from None

    headers = {
        "X-RateLimit-Limit": str(result.limit),
        "X-RateLimit-Remaining": str(result.remaining),
    }

    if not result.allowed:

        if result.retry_after > 0:

            headers["Retry-After"] = str(
                result.retry_after
            )

        raise HTTPException(
            status_code=429,
            detail={
                "message": "API key rate limit exceeded",
                "type": "rate_limit_error",
                "code": "rate_limit_exceeded",
            },
            headers=headers,
        )

    response.headers.update(headers)

    return result