from dataclasses import dataclass
from uuid import UUID, uuid4

from redis.asyncio import Redis


RATE_LIMIT_SCRIPT = """
local key = KEYS[1]

local limit = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local request_id = ARGV[3]

local server_time = redis.call("TIME")

local now_ms =
    tonumber(server_time[1]) * 1000 +
    math.floor(tonumber(server_time[2]) / 1000)

local cutoff = now_ms - window_ms

-- Remove expired requests.
redis.call(
    "ZREMRANGEBYSCORE",
    key,
    "-inf",
    cutoff
)

-- Count requests inside the current window.
local current_count = redis.call("ZCARD", key)

-- A zero RPM limit blocks all requests.
if limit == 0 then
    return {0, 0, 0}
end

-- Reject requests that exceed the configured limit.
if current_count >= limit then

    local index = current_count - limit

    local oldest = redis.call(
        "ZRANGE",
        key,
        index,
        index,
        "WITHSCORES"
    )

    local retry_ms =
        tonumber(oldest[2]) + window_ms - now_ms

    local retry_after =
        math.max(1, math.ceil(retry_ms / 1000))

    return {0, 0, retry_after}
end

-- Record the accepted request.
redis.call(
    "ZADD",
    key,
    now_ms,
    request_id
)

-- Automatically remove inactive keys.
redis.call(
    "PEXPIRE",
    key,
    window_ms
)

local remaining = limit - current_count - 1

return {1, remaining, 0}
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Result of a rate limit decision."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class SlidingWindowRateLimiter:
    """Distributed sliding-window rate limiter backed by Redis."""

    def __init__(
        self,
        redis: Redis,
        window_seconds: int = 60,
    ):

        if window_seconds <= 0:
            raise ValueError(
                "Window duration must be positive"
            )

        self.redis = redis
        self.window_ms = window_seconds * 1000

    @staticmethod
    def build_key(api_key_id: UUID) -> str:

        return f"tomato:ratelimit:{api_key_id}"

    async def check(
        self,
        api_key_id: UUID,
        limit: int,
    ) -> RateLimitResult:

        if limit < 0:
            raise ValueError(
                "Rate limit cannot be negative"
            )

        redis_key = self.build_key(api_key_id)

        request_id = uuid4().hex

        result = await self.redis.eval(
            RATE_LIMIT_SCRIPT,
            1,
            redis_key,
            limit,
            self.window_ms,
            request_id,
        )

        allowed, remaining, retry_after = result

        return RateLimitResult(
            allowed=bool(allowed),
            limit=limit,
            remaining=int(remaining),
            retry_after=int(retry_after),
        )