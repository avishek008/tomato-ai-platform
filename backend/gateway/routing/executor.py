import asyncio

import httpx

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.engine import routing_engine

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


class ProvidersUnavailableError(Exception):
    pass


class ProviderExecutor:

    async def execute(
        self,
        request: ChatCompletionRequest,
        policy: str,
        failed_provider: str | None = None,
    ) -> tuple[ChatCompletionResponse, str, bool]:

        # Temporary input estimate for mock routing
        input_tokens = sum(
            len(message.content.split())
            for message in request.messages
        )

        ranked_providers = routing_engine.rank_providers(
            policy=policy,
            requested_model=request.model,
            input_tokens=input_tokens,
            output_tokens=request.max_tokens,
        )

        for index, provider_name in enumerate(
            ranked_providers
        ):

            # Simulate provider failure for this request
            if provider_name == failed_provider:
                continue

            provider = provider_registry.get(
                provider_name
            )

            try:
                response = await asyncio.wait_for(
                    provider.chat_completion(request),
                    timeout=30.0,
                )

                fallback_used = index > 0

                return (
                    response,
                    provider_name,
                    fallback_used,
                )

            except httpx.HTTPStatusError as exc:

                status_code = exc.response.status_code

                if status_code == 429 or status_code >= 500:
                    continue

                raise

            except (
                TimeoutError,
                httpx.TransportError,
            ):
                continue

        raise ProvidersUnavailableError(
            "All available LLM providers failed"
        )


provider_executor = ProviderExecutor()