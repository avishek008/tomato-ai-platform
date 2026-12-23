from fastapi import Request
from redis.asyncio import Redis

from backend.shared.config import get_settings


def create_redis_client() -> Redis:
    """Create an asynchronous Redis client with connection pooling."""

    settings = get_settings()

    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        max_connections=10,
        socket_connect_timeout=2,
        socket_timeout=2,
        health_check_interval=30,
    )


async def get_redis(request: Request) -> Redis:
    """Return the application's shared Redis client."""

    return request.app.state.redis