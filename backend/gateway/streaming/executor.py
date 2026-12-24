import logging

import asyncio

from collections.abc import AsyncGenerator
from uuid import UUID

import anyio
import httpx

from backend.gateway.budgets.execution import (
    RequestBudget,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

from backend.gateway.resilience.circuit_breaker import (
    CircuitState,
)

from backend.gateway.routing.executor import (
    ProviderExecutor,
    ProvidersUnavailableError,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    TokenUsage,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)

from backend.gateway.tools.accumulator import (
    ToolAssemblyError,
    ToolCallAccumulator,
)

from backend.gateway.tools.schemas import (
    NamedToolChoice,
)


logger = logging.getLogger(
    "tomato.streaming.executor"
)

class StreamingExecutionError(Exception):
    """A provider stream failed after generation began."""


class StreamingExecutor:

    def __init__(
        self,
        executor: ProviderExecutor,
    ):

        self.executor = executor

    @staticmethod
    async def _close_stream(stream):

        if stream is None:
            return

        close = getattr(stream, "aclose", None)

        if close is not None:

            with anyio.move_on_after(
                5,
                shield=True,
            ):

                await close()

    @staticmethod
    async def _mark_pending(
        budget: RequestBudget,
        reservation_id: UUID,
    ):

        with anyio.move_on_after(
            5,
            shield=True,
        ):

            await budget.mark_pending(
                reservation_id
            )

    @staticmethod
    async def _settle(
        budget: RequestBudget,
        reservation_id: UUID,
        usage: TokenUsage,
    ):

        await budget.service.settle(
            budget.session,
            team_id=budget.tenant.team_id,
            reservation_id=reservation_id,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
        )

    async def _next_chunk(
        self,
        stream,
        deadline: float,
    ) -> ChatCompletionChunk:

        clock = asyncio.get_running_loop().time

        limit = min(
            deadline,
            clock() + self.executor.retry.attempt_timeout,
        )

        async with asyncio.timeout_at(limit):

            return await anext(stream)

    async def execute(
        self,
        request: ChatCompletionRequest,
        policy: str,
        budget: RequestBudget,
        failed_provider: str | None = None,
    ) -> AsyncGenerator[
        tuple[ChatCompletionChunk, str, bool],
        None,
    ]:

        if not request.stream:

            raise ValueError(
                "Streaming execution requires stream=True"
            )

        clock = asyncio.get_running_loop().time

        retry = self.executor.retry

        deadline = clock() + retry.total_timeout

        ranked = self.executor.engine.rank_providers(
            policy=policy,
            requested_model=request.model,
            input_tokens=request.routing_input_tokens(),
            output_tokens=request.max_tokens,
        )

        for index, name in enumerate(ranked):

            now = clock()

            if now >= deadline:
                break

            if name == failed_provider:
                continue

            breaker = self.executor.breakers[name]

            generation = breaker.acquire()

            if generation is None:

                logger.warning(
                    "Streaming provider skipped "
                    "provider=%s "
                    "circuit_state=%s "
                    "request_id=%s",
                    name,
                    breaker.state,
                    getattr(
                        budget,
                        "request_id",
                        None,
                    ),
                )

                continue

            try:

                provider = self.executor.registry.get(
                    name
                )

                metadata = self.executor.metadata[name]

                remaining = len(ranked) - index

                provider_deadline = now + (
                    deadline - now
                ) / remaining

                probe = (
                    breaker.state
                    == CircuitState.HALF_OPEN
                )

                retries = (
                    0 if probe else retry.max_retries
                )

                for attempt in range(retries + 1):

                    if (
                        generation != breaker.generation
                        or clock() >= provider_deadline
                    ):

                        break

                    reservation_id = await budget.reserve(
                        provider=metadata,
                        request=request,
                    )

                    if (
                        generation != breaker.generation
                        or clock() >= provider_deadline
                    ):

                        await budget.release(
                            reservation_id
                        )

                        break

                    stream = None

                    emitted = False

                    usage = None

                    finished = False

                    failure = None

                    tool_accumulator = (
                        ToolCallAccumulator()
                    )

                    allowed_tools = {
                        tool.function.name
                        for tool in (request.tools or [])
                    }

                    try:

                        stream = (
                            provider.stream_chat_completion(
                                request
                            )
                        )

                        while True:

                            # Before the first chunk,
                            # preserve time for fallback.
                            #
                            # After streaming begins,
                            # allow the remaining total
                            # request deadline.

                            current_deadline = (
                                deadline
                                if emitted
                                else provider_deadline
                            )

                            try:

                                chunk = await self._next_chunk(
                                    stream,
                                    current_deadline,
                                )

                            except StopAsyncIteration:

                                break

                            if chunk.usage is not None:

                                if usage is not None:

                                    raise InvalidProviderResponseError(
                                        "Duplicate usage chunk"
                                    )

                                if chunk.choices:

                                    raise InvalidProviderResponseError(
                                        "Usage chunk contains choices"
                                    )

                                usage = chunk.usage

                                continue

                            if usage is not None:

                                raise InvalidProviderResponseError(
                                    "Content after usage"
                                )

                            if finished:

                                raise InvalidProviderResponseError(
                                    "Content after finish"
                                )

                            for choice in chunk.choices:

                                tool_deltas = (
                                    choice.delta.tool_calls
                                    or []
                                )

                                if tool_deltas:

                                    if not allowed_tools:

                                        raise InvalidProviderResponseError(
                                            "Unexpected provider tool call"
                                        )

                                    if request.tool_choice == "none":

                                        raise InvalidProviderResponseError(
                                            "Tool calls are disabled"
                                        )

                                    for tool_delta in tool_deltas:

                                        try:

                                            tool_accumulator.add(
                                                tool_delta
                                            )

                                        except ToolAssemblyError:

                                            raise InvalidProviderResponseError(
                                                "Invalid tool call fragment"
                                            ) from None

                                reason = choice.finish_reason

                                if reason is None:

                                    continue

                                if reason == "tool_calls":

                                    try:

                                        calls = (
                                            tool_accumulator.finalize()
                                        )

                                    except ToolAssemblyError:

                                        raise InvalidProviderResponseError(
                                            "Incomplete streaming tool call"
                                        ) from None

                                    if (
                                        request.parallel_tool_calls
                                        is False
                                        and len(calls) > 1
                                    ):

                                        raise InvalidProviderResponseError(
                                            "Parallel tool calls are disabled"
                                        )

                                    for call in calls:

                                        if (
                                            call.function.name
                                            not in allowed_tools
                                        ):

                                            raise InvalidProviderResponseError(
                                                "Unknown function requested"
                                            )

                                        if isinstance(
                                            request.tool_choice,
                                            NamedToolChoice,
                                        ):

                                            selected = (
                                                request.tool_choice
                                                .function.name
                                            )

                                            if (
                                                call.function.name
                                                != selected
                                            ):

                                                raise InvalidProviderResponseError(
                                                    "Unexpected selected function"
                                                )

                                elif (
                                    tool_accumulator.has_calls
                                    and reason != "length"
                                ):

                                    raise InvalidProviderResponseError(
                                        "Unexpected tool finish reason"
                                    )

                                elif (
                                    reason == "stop"
                                    and (
                                        request.tool_choice == "required"
                                        or isinstance(
                                            request.tool_choice,
                                            NamedToolChoice,
                                        )
                                    )
                                ):

                                    raise InvalidProviderResponseError(
                                        "Required tool call missing"
                                    )

                                finished = True

                            emitted = True

                            yield (
                                chunk,
                                name,
                                index > 0,
                            )

                        if (
                            not emitted
                            or not finished
                            or usage is None
                        ):

                            raise InvalidProviderResponseError(
                                "Incomplete provider stream"
                            )

                    except (
                        asyncio.CancelledError,
                        GeneratorExit,
                    ):

                        await self._mark_pending(
                            budget,
                            reservation_id,
                        )

                        raise

                    except (
                        TimeoutError,
                        httpx.HTTPError,
                        InvalidProviderResponseError,
                    ) as exc:

                        failure = exc

                        status_code = None

                        reason = type(exc).__name__

                        if isinstance(
                            exc,
                            httpx.HTTPStatusError,
                        ):

                            status_code = (
                                exc.response.status_code
                            )

                        elif isinstance(
                            exc,
                            InvalidProviderResponseError,
                        ):

                            # Only expose known internal
                            # protocol classifications.

                            known_reasons = {
                                "Invalid provider streaming chunk",
                                "Invalid provider streaming usage",
                                "Invalid streaming delta",
                                "Provider stream identity changed",
                                "Provider stream has no token usage",
                                "Provider stream has no finish reason",
                                "Provider stream ended without [DONE]",
                                "Provider returned an empty stream",
                                "Invalid provider streaming JSON",
                                "Invalid tool call fragment",
                                "Incomplete streaming tool call",
                                "Unexpected provider tool call",
                                "Unknown function requested",
                                "Unexpected tool finish reason",
                                "Required tool call missing",
                                "Expected an SSE provider response",
                                "Upstream provider reported a streaming error",
                                "Legacy function_call streaming is unsupported",
                            }

                            if str(exc) in known_reasons:

                                reason = str(exc)

                        logger.warning(
                            "Streaming attempt failed "
                            "provider=%s "
                            "attempt=%s "
                            "error_type=%s "
                            "reason=%s "
                            "http_status=%s "
                            "emitted=%s "
                            "request_id=%s",
                            name,
                            attempt + 1,
                            type(exc).__name__,
                            reason,
                            status_code,
                            emitted,
                            getattr(
                                budget,
                                "request_id",
                                None,
                            ),
                        )

                    except Exception:

                        await self._mark_pending(
                            budget,
                            reservation_id,
                        )

                        raise

                    finally:

                        await self._close_stream(
                            stream
                        )

                    if failure is None:

                        # Settlement is outside
                        # inference retry handling.

                        await self._settle(
                            budget,
                            reservation_id,
                            usage,
                        )

                        breaker.record_success(
                            generation
                        )

                        yield (
                            ChatCompletionChunk(
                                id=chunk.id,
                                created=chunk.created,
                                model=chunk.model,
                                choices=[],
                                usage=usage,
                            ),
                            name,
                            index > 0,
                        )

                        return

                    if emitted:

                        # Never switch providers after
                        # delivering a response chunk.

                        await self._mark_pending(
                            budget,
                            reservation_id,
                        )

                        breaker.record_failure(
                            generation
                        )

                        raise StreamingExecutionError(
                            "Provider stream interrupted"
                        ) from None

                    await budget.handle_failure(
                        reservation_id,
                        failure,
                    )

                    if isinstance(
                        failure,
                        InvalidProviderResponseError,
                    ):

                        break

                    if isinstance(
                        failure,
                        httpx.HTTPStatusError,
                    ):

                        status = failure.response.status_code

                        if status in (401, 403):
                            break

                        # Streaming HTTP errors may have
                        # unread response bodies.
                        if (
                            status == 429
                            and not failure.response.is_stream_consumed
                        ):

                            break

                        if (
                            status == 429
                            and self.executor._quota_exhausted(
                                failure
                            )
                        ):

                            break

                    if not retry.is_retryable(failure):

                        raise failure

                    if attempt == retries:
                        break

                    delay = retry.calculate_delay(
                        attempt
                    )

                    if (
                        clock() + delay
                        >= provider_deadline
                    ):

                        break

                    await asyncio.sleep(delay)

                breaker.record_failure(generation)

            finally:

                breaker.release_probe(generation)

        raise ProvidersUnavailableError(
            "All streaming providers are unavailable"
        )