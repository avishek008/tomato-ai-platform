from typing import Annotated

from backend.gateway.cache.service import lookup, remember
from backend.gateway.tracing.middleware import bind_trace
from backend.gateway.published_prompts import PromptRun, resolve_prompt

import httpx

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Path,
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

from backend.gateway.guardrails.structured_output import InvalidContract, InvalidOutput, contract
from backend.gateway.guardrails.exceptions import RedactionError
from backend.gateway.guardrails.redactor import redact_request
from backend.gateway.guardrails.topics import BlockedTopicError, enforce_topics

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

from backend.gateway.streaming.executor import (
    StreamingExecutor,
    StreamingExecutionError,
)

from backend.gateway.streaming.response import (
    GatewayStreamingResponse,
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
    responses={
        200: {
            "description": (
                "Chat completion or SSE stream"
            ),
            "content": {
                "text/event-stream": {
                    "schema": {
                        "type": "string"
                    }
                }
            },
        },
        403: {
            "description": "Team disabled or content policy violation"
        },
        401: {
            "description": "Authentication failed"
        },
        429: {
            "description": "Rate or budget limit exceeded"
        },
        503: {
            "description": "Provider or accounting unavailable"
        },
    },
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
) -> ChatCompletionResponse | GatewayStreamingResponse:

    return await _execute_chat(request, http_request, response, tenant, redis, session,
                               x_tomato_chaos)


@router.post("/prompts/{slug}/chat/completions", response_model=ChatCompletionResponse,
             responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}})
async def run_prompt(
    slug: Annotated[str, Path(pattern=r"^[a-z][a-z0-9_-]{0,63}$")],
    request: PromptRun,
    http_request: Request,
    response: Response,
    tenant: Annotated[TenantContext, Depends(get_current_tenant)],
    redis: Annotated[Redis, Depends(get_redis)],
    session: Annotated[AsyncSession, Depends(get_db)],
    x_tomato_chaos: Annotated[str | None, Header(alias="X-Tomato-Chaos")] = None,
) -> ChatCompletionResponse | GatewayStreamingResponse:
    return await _execute_chat(request, http_request, response, tenant, redis, session,
                               x_tomato_chaos, slug=slug)


async def _execute_chat(request, http_request, response, tenant, redis, session,
                        x_tomato_chaos, *, slug=None):
    budget = RequestBudget(
        session=session,
        tenant=tenant,
    )

    bind_trace(http_request.scope, budget, request.stream)

    if slug is None and request.response_format is not None:
        try:
            schema = contract(request.response_format)
            if schema is not None and (request.stream or request.has_tool_context()):
                raise InvalidContract()
        except InvalidContract:
            raise HTTPException(
                status_code=422,
                detail={"message": "Invalid response format or unsupported combination",
                        "type": "invalid_request_error", "code": "invalid_response_format"},
            ) from None

    await enforce_rate_limit(
        tenant=tenant,
        redis=redis,
        response=response,
    )

    if slug is not None:
        request, version = await resolve_prompt(session, tenant.team_id, slug, request)

    # Both execution paths and all retries use the same sanitized copy.
    try:
        enforce_topics(request, tenant.blocked_topics)
        sanitized = redact_request(request)
        request = sanitized.request
    except BlockedTopicError:
        raise HTTPException(
            status_code=403,
            detail={
                "message": "Request violates team content policy",
                "type": "guardrail_error",
                "code": "blocked_topic",
            },
        ) from None
    except RedactionError:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Unable to sanitize request",
                "type": "guardrail_error",
                "code": "redaction_failed",
            },
        ) from None

    settings = get_settings()

    executor = getattr(
        http_request.app.state,
        "provider_executor",
        provider_executor,
    )

    evaluation_mode = http_request.headers.get("X-Tomato-Evaluation")
    if evaluation_mode is not None:
        if (evaluation_mode not in ("mock", "live") or evaluation_mode != settings.provider_mode
                or slug is not None or request.stream
                or request.model not in {p.model for p in executor.metadata.values()}):
            raise HTTPException(422, detail={"code": "invalid_evaluation_target"})

    failed_provider = None

    if settings.eval_enabled and x_tomato_chaos:

        prefix = "fail-provider="

        if x_tomato_chaos.startswith(prefix):

            failed_provider = x_tomato_chaos[
                len(prefix):
            ].strip()

    request_headers = {
        "X-Tomato-Request-ID": str(
            budget.request_id
        )
    }

    if slug is not None:
        request_headers["X-Tomato-Prompt-Version"] = str(version)
        request_headers["X-Tomato-Cache"] = "BYPASS"

    try:

        if request.stream:

            streaming_executor = StreamingExecutor(
                executor
            )

            stream = streaming_executor.execute(
                request=request,
                policy=tenant.routing_policy,
                budget=budget,
                failed_provider=failed_provider,
            )

            try:

                # Prefetch before sending HTTP 200.
                first = await anext(stream)

                _, provider_name, fallback_used = first

                # FastAPI's injected Response headers
                # must be copied into StreamingResponse.
                stream_headers = {
                    key: value
                    for key, value in response.headers.items()
                    if key.lower().startswith(
                        "x-ratelimit-"
                    )
                }

                stream_headers.update(
                    request_headers
                )

                stream_headers[
                    "X-Tomato-Provider"
                ] = provider_name

                stream_headers[
                    "X-Tomato-Fallback"
                ] = str(fallback_used).lower()

                return GatewayStreamingResponse(
                    stream=stream,
                    first=first,
                    request_id=str(
                        budget.request_id
                    ),
                    headers=stream_headers,
                )

            except BaseException:

                await stream.aclose()

                raise

        plan = None
        if evaluation_mode is not None:
            request_headers["X-Tomato-Cache"] = "BYPASS"
        if slug is None and evaluation_mode is None:
            plan, cached = await lookup(
                http_request.app.state, settings, session, executor, tenant, request,
                sanitized.total > 0, failed_provider, request_headers,
            )
            if cached is not None:
                response.headers.update(request_headers)
                return cached

        completion, provider_name, fallback_used = (
            await executor.execute(
                request=request,
                policy=tenant.routing_policy,
                failed_provider=failed_provider,
                budget=budget,
            )
        )

        await remember(plan, session, settings, budget, completion,
                       provider_name, fallback_used)

    except InvalidOutput:
        raise HTTPException(
            status_code=502,
            detail={"message": "Provider did not return a valid structured response",
                    "type": "provider_error", "code": "invalid_structured_output"},
            headers=request_headers,
        ) from None

    except InsufficientINRBudgetError:

        raise HTTPException(
            status_code=429,
            detail={
                "message": "Team INR budget exceeded",
                "type": "budget_error",
                "code": "inr_budget_exceeded",
            },
            headers=request_headers,
        ) from None

    except InsufficientTokenBudgetError:

        raise HTTPException(
            status_code=429,
            detail={
                "message": "Team token budget exceeded",
                "type": "budget_error",
                "code": "token_budget_exceeded",
            },
            headers=request_headers,
        ) from None

    except (BudgetError, SQLAlchemyError):

        raise HTTPException(
            status_code=503,
            detail={
                "message": "Budget accounting unavailable",
                "type": "service_error",
                "code": "budget_service_unavailable",
            },
            headers=request_headers,
        ) from None

    except (
        ProvidersUnavailableError,
        StreamingExecutionError,
        StopAsyncIteration,
    ):

        raise HTTPException(
            status_code=503,
            detail="All LLM providers are unavailable",
            headers=request_headers,
        ) from None

    except httpx.HTTPStatusError as exc:

        if exc.response.status_code in (400, 422):

            raise HTTPException(
                status_code=400,
                detail="The provider rejected the request",
                headers=request_headers,
            ) from None

        raise HTTPException(
            status_code=502,
            detail="Upstream provider request failed",
            headers=request_headers,
        ) from None

    response.headers["X-Tomato-Provider"] = (
        provider_name
    )

    response.headers["X-Tomato-Fallback"] = (
        str(fallback_used).lower()
    )

    response.headers.update(
        request_headers
    )

    return completion