from typing import Annotated

import httpx

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)

from redis.asyncio import Redis

from sqlalchemy.exc import SQLAlchemyError

from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.auth import (
    TenantContext,
    get_current_tenant,
)

from backend.gateway.budgets.execution import (
    RequestBudget,
)

from backend.gateway.budgets.exceptions import (
    BudgetError,
    InsufficientINRBudgetError,
    InsufficientTokenBudgetError,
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

from backend.shared.database import get_db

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
    http_request: Request,
    response: Response,
    tenant: Annotated[
        TenantContext,
        Depends(get_current_tenant),
    ],
    redis: Annotated[
        Redis,
        Depends(get_redis),
    ],
    session: Annotated[
        AsyncSession,
        Depends(get_db),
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

    executor = getattr(
        http_request.app.state,
        "provider_executor",
        provider_executor,
    )

    budget = RequestBudget(
        session=session,
        tenant=tenant,
    )

    failed_provider = None

    if settings.eval_enabled and x_tomato_chaos:

        prefix = "fail-provider="

        if x_tomato_chaos.startswith(prefix):

            failed_provider = x_tomato_chaos[
                len(prefix):
            ].strip()

    try:

        completion, provider_name, fallback_used = (
            await executor.execute(
                request=request,
                policy=tenant.routing_policy,
                failed_provider=failed_provider,
                budget=budget,
            )
        )

    except InsufficientINRBudgetError:

        raise HTTPException(
            status_code=429,
            detail={
                "message": "Team INR budget exceeded",
                "type": "budget_error",
                "code": "inr_budget_exceeded",
            },
            headers={
                "X-Tomato-Request-ID": str(
                    budget.request_id
                ),
            },
        ) from None

    except InsufficientTokenBudgetError:

        raise HTTPException(
            status_code=429,
            detail={
                "message": "Team token budget exceeded",
                "type": "budget_error",
                "code": "token_budget_exceeded",
            },
            headers={
                "X-Tomato-Request-ID": str(
                    budget.request_id
                ),
            },
        ) from None

    except (BudgetError, SQLAlchemyError):

        raise HTTPException(
            status_code=503,
            detail={
                "message": "Budget accounting unavailable",
                "type": "service_error",
                "code": "budget_service_unavailable",
            },
            headers={
                "X-Tomato-Request-ID": str(
                    budget.request_id
                ),
            },
        ) from None

    except ProvidersUnavailableError:

        raise HTTPException(
            status_code=503,
            detail="All LLM providers are unavailable",
            headers={
                "X-Tomato-Request-ID": str(
                    budget.request_id
                ),
            },
        ) from None

    except httpx.HTTPStatusError as exc:

        if exc.response.status_code in (400, 422):

            raise HTTPException(
                status_code=400,
                detail="The provider rejected the request",
            ) from None

        raise HTTPException(
            status_code=502,
            detail="Upstream provider request failed",
        ) from None

    response.headers["X-Tomato-Provider"] = (
        provider_name
    )

    response.headers["X-Tomato-Fallback"] = (
        str(fallback_used).lower()
    )

    response.headers["X-Tomato-Request-ID"] = (
        str(budget.request_id)
    )

    return completion