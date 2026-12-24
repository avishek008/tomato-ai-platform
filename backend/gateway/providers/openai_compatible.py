from collections.abc import AsyncIterator

import httpx

from pydantic import SecretStr, ValidationError

from backend.gateway.providers.base import (
    BaseLLMProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)

from backend.gateway.streaming.parser import (
    StreamProtocolError,
    StreamProviderError,
)

from backend.gateway.streaming.upstream import (
    bounded_stream_lines,
    normalize_provider_stream,
)


class InvalidProviderResponseError(Exception):
    """Provider returned an invalid completion response."""


class OpenAICompatibleProvider(BaseLLMProvider):
    """Shared adapter for OpenAI-compatible chat APIs."""
    allow_missing_tool_index: bool = False
    allow_openrouter_usage_trailer: bool = False

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        endpoint: str,
        api_key: SecretStr,
        model_name: str,
    ):

        if not api_key.get_secret_value().strip():

            raise ValueError(
                "Provider API key is missing"
            )

        if not model_name.strip():

            raise ValueError(
                "Provider model name is missing"
            )

        self.client = client

        self.endpoint = endpoint

        self.api_key = api_key

        self.model_name = model_name

    def build_payload(
        self,
        request: ChatCompletionRequest,
    ) -> dict:

        payload = {
            "model": self.model_name,

            "messages": [
                message.model_dump(
                    mode="json",
                    exclude_none=True,
                )
                for message in request.messages
            ],

            "temperature": request.temperature,

            "max_completion_tokens": (
                request.max_tokens
            ),

            "stream": False,
        }

        if request.tools is not None:

            payload["tools"] = [
                tool.model_dump(
                    mode="json",
                    exclude_none=True,
                )
                for tool in request.tools
            ]

        if request.tool_choice is not None:

            if isinstance(
                request.tool_choice,
                str,
            ):

                payload["tool_choice"] = (
                    request.tool_choice
                )

            else:

                payload["tool_choice"] = (
                    request.tool_choice.model_dump(
                        mode="json",
                        exclude_none=True,
                    )
                )

        if request.parallel_tool_calls is not None:

            payload["parallel_tool_calls"] = (
                request.parallel_tool_calls
            )

        return payload

    def build_stream_payload(
        self,
        request: ChatCompletionRequest,
    ) -> dict:

        payload = self.build_payload(request)

        payload["stream"] = True

        payload["stream_options"] = {
            "include_usage": True
        }

        return payload

    def build_headers(
        self,
    ) -> dict[str, str]:

        return {
            "Authorization": (
                f"Bearer {self.api_key.get_secret_value()}"
            ),
            "Content-Type": "application/json",
        }

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:

        if request.stream:

            raise NotImplementedError(
                "Streaming requires the streaming interface"
            )

        payload = self.build_payload(request)

        response = await self.client.post(
            self.endpoint,
            headers=self.build_headers(),
            json=payload,
        )

        response.raise_for_status()

        try:

            return ChatCompletionResponse.model_validate(
                response.json()
            )

        except (ValidationError, ValueError):

            raise InvalidProviderResponseError(
                "Invalid provider completion response"
            ) from None

    async def stream_chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatCompletionChunk]:

        if not request.stream:

            raise ValueError(
                "Streaming requires stream=True"
            )

        payload = self.build_stream_payload(
            request
        )

        headers = self.build_headers()

        headers["Accept"] = "text/event-stream"

        async with self.client.stream(
            "POST",
            self.endpoint,
            headers=headers,
            json=payload,
        ) as response:

            response.raise_for_status()

            content_type = response.headers.get(
                "content-type",
                "",
            )

            media_type = (
                content_type
                .split(";", 1)[0]
                .strip()
                .lower()
            )

            if media_type != "text/event-stream":

                raise InvalidProviderResponseError(
                    "Expected an SSE provider response"
                )

            try:

                lines = bounded_stream_lines(
                    response.aiter_bytes()
                )

                async for chunk in (
                    normalize_provider_stream(
                        lines,
                        allow_missing_tool_index=(
                            self.allow_missing_tool_index
                        ),
                        allow_openrouter_usage_trailer=(
                            self.allow_openrouter_usage_trailer
                        ),
                    )
                ):

                    yield chunk

            except (
                StreamProtocolError,
                StreamProviderError,
            ) as exc:

                raise InvalidProviderResponseError(
                    str(exc)
                ) from None