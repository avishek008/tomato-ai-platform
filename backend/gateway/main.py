import asyncio
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError

from backend.gateway.router import router as chat_router
from backend.gateway.tracing.middleware import TraceMiddleware
from backend.gateway.tracing.api import router as trace_router
from backend.shared.config import get_settings

from backend.shared.redis_client import (
    create_redis_client,
    get_redis,
)

import httpx

from backend.gateway.providers.factory import (
    create_provider_runtime,
)

from backend.gateway.routing.engine import RoutingEngine

from backend.gateway.routing.executor import (
    ProviderExecutor,
)


settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):

    redis = create_redis_client()

    app.state.redis = redis

    try:

        timeout = httpx.Timeout(
            settings.provider_request_timeout,
            connect=settings.provider_connect_timeout,
        )

        limits = httpx.Limits(
            max_connections=(
                settings.provider_max_connections
            ),
            max_keepalive_connections=min(
                10,
                settings.provider_max_connections,
            ),
        )

        async with httpx.AsyncClient(
            timeout=timeout,
            limits=limits,
            follow_redirects=False,
            trust_env=False,
        ) as client:

            runtime = create_provider_runtime(
                settings=settings,
                client=client,
            )

            engine = RoutingEngine(
                registry=runtime.registry,
                metadata=runtime.metadata,
            )

            executor = ProviderExecutor(
                engine=engine,
            )

            app.state.provider_runtime = runtime

            app.state.provider_registry = runtime.registry

            app.state.routing_engine = engine

            app.state.provider_executor = executor

            from backend.gateway.cache.service import setup_cache
            await setup_cache(app.state, settings)

            from backend.gateway.tracing.writer import tracing_lifespan
            from backend.shared.database import AsyncSessionLocal

            async with tracing_lifespan(app.state, AsyncSessionLocal):
                yield

    finally:

        await redis.aclose()


app = FastAPI(
    title="Tomato AI Gateway",
    description="Centralized LLM Gateway for Tomato AI Platform",
    version="0.2.0",
    lifespan=lifespan,
)


app.add_middleware(TraceMiddleware)
app.include_router(chat_router)
app.include_router(trace_router)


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