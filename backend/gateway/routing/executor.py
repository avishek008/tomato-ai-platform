import asyncio

import httpx

from backend.gateway.budgets.execution import (
    RequestBudget,
)

from backend.gateway.guardrails.repair import prepare, validate_or_repair
from backend.gateway.guardrails.structured_output import InvalidOutput

from backend.gateway.providers.base import (
    BaseLLMProvider,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

from backend.gateway.routing.engine import (
    RoutingEngine,
    routing_engine,
)

from backend.gateway.resilience.circuit_breaker import (
    CircuitBreaker,
    CircuitState,
)

from backend.gateway.resilience.retry import (
    RetryPolicy,
    retry_policy,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


class ProvidersUnavailableError(Exception):
    pass


class ProviderExecutor:

    def __init__(
        self,
        policy: RetryPolicy = retry_policy,
        *,
        engine: RoutingEngine = routing_engine,
    ):

        self.retry = policy

        self.engine = engine

        self.registry = engine.registry

        self.metadata = engine.metadata

        self.breakers = {
            name: CircuitBreaker()
            for name in self.registry.list_providers()
        }

    @staticmethod
    def _quota_exhausted(
        exc: httpx.HTTPStatusError,
    ) -> bool:

        if exc.response.status_code != 429:
            return False

        try:
            payload = exc.response.json()

        except ValueError:
            return False

        if not isinstance(payload, dict):
            return False

        error = payload.get("error")

        if not isinstance(error, dict):
            return False

        return (
            error.get("type") == "insufficient_quota"
            or error.get("code") in (
                "insufficient_quota",
                "credit_balance_exhausted",
            )
        )

    async def _attempt(
        self,
        provider_name: str,
        provider: BaseLLMProvider,
        request: ChatCompletionRequest,
        breaker: CircuitBreaker,
        generation: int,
        end: float,
        budget: RequestBudget | None = None,
        *,
        single_attempt: bool = False,
    ) -> ChatCompletionResponse | None:

        clock = asyncio.get_running_loop().time

        probe = breaker.state == CircuitState.HALF_OPEN

        retries = 0 if probe or single_attempt else self.retry.max_retries

        for attempt in range(retries + 1):

            if generation != breaker.generation:
                break

            if clock() >= end:
                break

            reservation_id = None

            # Reserve before each individual provider call.
            if budget is not None:

                reservation_id = await budget.reserve(
                    provider=self.metadata[provider_name],
                    request=request,
                )

            # Reservation may have waited for a database lock.
            # Release it if inference can no longer begin.
            if (
                clock() >= end
                or generation != breaker.generation
            ):

                if (
                    budget is not None
                    and reservation_id is not None
                ):
                    await budget.release(
                        reservation_id
                    )

                break

            limit = min(
                end,
                clock() + self.retry.attempt_timeout,
            )

            try:

                async with asyncio.timeout_at(limit):

                    completion = (
                        await provider.chat_completion(
                            request
                        )
                    )

            except asyncio.CancelledError as exc:

                if (
                    budget is not None
                    and reservation_id is not None
                ):

                    await budget.handle_failure(
                        reservation_id,
                        exc,
                    )

                raise

            except InvalidProviderResponseError as exc:

                if (
                    budget is not None
                    and reservation_id is not None
                ):

                    await budget.handle_failure(
                        reservation_id,
                        exc,
                    )

                break

            except (TimeoutError, httpx.HTTPError) as exc:

                if (
                    budget is not None
                    and reservation_id is not None
                ):

                    await budget.handle_failure(
                        reservation_id,
                        exc,
                    )

                if isinstance(exc, httpx.HTTPStatusError):

                    status = exc.response.status_code

                    if self._quota_exhausted(exc):
                        break

                    if status in (401, 403):
                        break

                if not self.retry.is_retryable(exc):
                    raise

                if attempt == retries:
                    break

                delay = self.retry.calculate_delay(
                    attempt
                )

                if clock() + delay >= end:
                    break

                await asyncio.sleep(delay)

                continue

            except Exception as exc:

                # Unexpected provider failures may still
                # have incurred a charge.
                if (
                    budget is not None
                    and reservation_id is not None
                ):

                    await budget.mark_pending(
                        reservation_id
                    )

                raise

            # Settlement is outside the provider retry block.
            # An accounting failure must never repeat inference.
            if (
                budget is not None
                and reservation_id is not None
            ):

                await budget.settle(
                    reservation_id,
                    completion,
                )

            return completion

        return None

    async def execute(
        self,
        request: ChatCompletionRequest,
        policy: str,
        failed_provider: str | None = None,
        *,
        budget: RequestBudget | None = None,
    ) -> tuple[ChatCompletionResponse, str, bool]:

        # Prevent unmetered execution of live providers.
        if budget is None and any(
            name not in (
                "mock-primary",
                "mock-secondary",
            )
            for name in self.registry.list_providers()
        ):

            raise RuntimeError(
                "Live provider execution requires budget accounting"
            )

        clock = asyncio.get_running_loop().time

        deadline = clock() + self.retry.total_timeout

        request, schema = prepare(request)
        input_tokens = request.routing_input_tokens()

        ranked = self.engine.rank_providers(
            policy=policy,
            requested_model=request.model,
            input_tokens=input_tokens,
            output_tokens=request.max_tokens,
        )

        for index, name in enumerate(ranked):

            now = clock()

            if now >= deadline:
                break

            # Chaos-skipped providers consume no budget.
            if name == failed_provider:
                continue

            breaker = self.breakers[name]

            generation = breaker.acquire()

            # Open circuits consume no budget.
            if generation is None:
                continue

            try:

                remaining = len(ranked) - index

                end = now + (
                    deadline - now
                ) / remaining

                result = await self._attempt(
                    provider_name=name,
                    provider=self.registry.get(name),
                    request=request,
                    breaker=breaker,
                    generation=generation,
                    end=end,
                    budget=budget,
                )

                if result is None:

                    breaker.record_failure(generation)

                    continue

                if schema is not None:
                    async def repair_once(corrected):
                        if breaker.state == CircuitState.HALF_OPEN or clock() >= deadline:
                            return None
                        try:
                            return await self._attempt(
                                provider_name=name,
                                provider=self.registry.get(name),
                                request=corrected,
                                breaker=breaker,
                                generation=generation,
                                end=deadline,
                                budget=budget,
                                single_attempt=True,
                            )
                        except httpx.HTTPError:
                            raise InvalidOutput("Repair unavailable") from None

                    try:
                        result = await validate_or_repair(request, schema, result, repair_once)
                    except InvalidOutput:
                        breaker.record_failure(generation)
                        raise

                breaker.record_success(generation)

                return result, name, index > 0

            finally:

                breaker.release_probe(generation)

        raise ProvidersUnavailableError(
            "All available LLM providers failed"
        )


provider_executor = ProviderExecutor()