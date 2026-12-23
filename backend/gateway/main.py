import asyncio
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError

from backend.gateway.router import router as chat_router
from backend.shared.config import get_settings

from backend.shared.redis_client import (
    create_redis_client,
    get_redis,
)


settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application resources during startup and shutdown."""

    redis = create_redis_client()

    app.state.redis = redis

    try:
        yield

    finally:
        await redis.aclose()


app = FastAPI(
    title="Tomato AI Gateway",
    description="Centralized LLM Gateway for Tomato AI Platform",
    version="0.2.0",
    lifespan=lifespan,
)


app.include_router(chat_router)


if settings.eval_enabled:
    from backend.control_plane.router import router as eval_router

    app.include_router(eval_router)


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": "tomato-ai-gateway",
        "version": app.version,
    }


@app.get("/ready", tags=["Health"])
async def readiness_check(
    redis: Annotated[Redis, Depends(get_redis)],
):

    try:
        async with asyncio.timeout(2):
            connected = await redis.ping()

        if not connected:
            raise HTTPException(
                status_code=503,
                detail="Redis is unavailable",
            )

    except (RedisError, TimeoutError):
        raise HTTPException(
            status_code=503,
            detail="Redis is unavailable",
        ) from None

    return {
        "status": "ready",
        "redis": "connected",
    }