import asyncio

import httpx

from backend.gateway.providers.base import BaseLLMProvider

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
        provider: BaseLLMProvider,
        request: ChatCompletionRequest,
        breaker: CircuitBreaker,
        generation: int,
        end: float,
    ) -> ChatCompletionResponse | None:

        clock = asyncio.get_running_loop().time

        probe = breaker.state == CircuitState.HALF_OPEN

        retries = 0 if probe else self.retry.max_retries

        for attempt in range(retries + 1):

            if generation != breaker.generation:
                break

            if clock() >= end:
                break

            try:

                limit = min(
                    end,
                    clock() + self.retry.attempt_timeout,
                )

                async with asyncio.timeout_at(limit):

                    return await provider.chat_completion(
                        request
                    )

            except InvalidProviderResponseError:

                # Invalid provider output cannot be trusted.
                # Move to the next provider.
                break

            except (TimeoutError, httpx.HTTPError) as exc:

                if isinstance(exc, httpx.HTTPStatusError):

                    status = exc.response.status_code

                    # Retrying cannot restore exhausted credits.
                    if self._quota_exhausted(exc):
                        break

                    # Provider credential or access failure.
                    if status in (401, 403):
                        break

                if not self.retry.is_retryable(exc):
                    raise

                if attempt == retries:
                    break

                delay = self.retry.calculate_delay(attempt)

                if clock() + delay >= end:
                    break

                await asyncio.sleep(delay)

        return None

    async def execute(
        self,
        request: ChatCompletionRequest,
        policy: str,
        failed_provider: str | None = None,
    ) -> tuple[ChatCompletionResponse, str, bool]:

        clock = asyncio.get_running_loop().time

        deadline = clock() + self.retry.total_timeout

        input_tokens = sum(
            len(message.content.split())
            for message in request.messages
        )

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

            # Request-scoped chaos injection.
            if name == failed_provider:
                continue

            breaker = self.breakers[name]

            generation = breaker.acquire()

            if generation is None:
                continue

            try:

                remaining = len(ranked) - index

                end = now + (
                    deadline - now
                ) / remaining

                result = await self._attempt(
                    provider=self.registry.get(name),
                    request=request,
                    breaker=breaker,
                    generation=generation,
                    end=end,
                )

                if result is None:

                    breaker.record_failure(generation)

                    continue

                breaker.record_success(generation)

                return result, name, index > 0

            finally:

                breaker.release_probe(generation)

        raise ProvidersUnavailableError(
            "All available LLM providers failed"
        )


provider_executor = ProviderExecutor()