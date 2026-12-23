import asyncio

import httpx

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.engine import (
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
    ):

        self.retry = policy

        self.breakers = {
            name: CircuitBreaker()
            for name in provider_registry.list_providers()
        }

    async def _attempt(
        self,
        provider,
        request: ChatCompletionRequest,
        breaker: CircuitBreaker,
        generation: int,
        end: float,
    ) -> ChatCompletionResponse | None:

        clock = asyncio.get_running_loop().time

        # Half-open providers receive only one probe
        probe = breaker.state == CircuitState.HALF_OPEN

        retries = 0 if probe else self.retry.max_retries

        for attempt in range(retries + 1):

            # Stop if the circuit changed or time expired
            if generation != breaker.generation or clock() >= end:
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

            except (TimeoutError, httpx.HTTPError) as exc:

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

        ranked = routing_engine.rank_providers(
            policy=policy,
            requested_model=request.model,
            input_tokens=sum(
                len(message.content.split())
                for message in request.messages
            ),
            output_tokens=request.max_tokens,
        )

        for index, name in enumerate(ranked):

            now = clock()

            if now >= deadline:
                break

            # Request-scoped chaos injection
            if name == failed_provider:
                continue

            breaker = self.breakers[name]

            generation = breaker.acquire()

            # Circuit is open or another probe is running
            if generation is None:
                continue

            try:

                # Reserve time for remaining providers
                remaining = len(ranked) - index

                end = now + (
                    deadline - now
                ) / remaining

                result = await self._attempt(
                    provider_registry.get(name),
                    request,
                    breaker,
                    generation,
                    end,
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