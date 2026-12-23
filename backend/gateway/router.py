from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Response,
)

from redis.asyncio import Redis

from backend.gateway.auth import (
    TenantContext,
    get_current_tenant,
)

from backend.gateway.limits.dependencies import (
    enforce_rate_limit,
)

from backend.gateway.routing.executor import (
    ProvidersUnavailableError,
    provider_executor,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)

from backend.shared.config import get_settings
from backend.shared.redis_client import get_redis


router = APIRouter(
    prefix="/v1",
    tags=["Chat Completions"],
)


@router.post(
    "/chat/completions",
    response_model=ChatCompletionResponse,
)
async def chat_completions(
    request: ChatCompletionRequest,
    response: Response,
    tenant: Annotated[
        TenantContext,
        Depends(get_current_tenant),
    ],
    redis: Annotated[
        Redis,
        Depends(get_redis),
    ],
    x_tomato_chaos: Annotated[
        str | None,
        Header(alias="X-Tomato-Chaos"),
    ] = None,
) -> ChatCompletionResponse:

    if request.stream:
        raise HTTPException(
            status_code=501,
            detail="Streaming is not implemented yet",
        )

    await enforce_rate_limit(
        tenant=tenant,
        redis=redis,
        response=response,
    )

    settings = get_settings()

    failed_provider = None

    if settings.eval_enabled and x_tomato_chaos:

        prefix = "fail-provider="

        if x_tomato_chaos.startswith(prefix):

            failed_provider = x_tomato_chaos[
                len(prefix):
            ].strip()

    try:
        completion, provider_name, fallback_used = (
            await provider_executor.execute(
                request=request,
                policy=tenant.routing_policy,
                failed_provider=failed_provider,
            )
        )

    except ProvidersUnavailableError:

        raise HTTPException(
            status_code=503,
            detail="All LLM providers are unavailable",
        )

    response.headers["X-Tomato-Provider"] = provider_name

    response.headers["X-Tomato-Fallback"] = (
        str(fallback_used).lower()
    )

    return completion