import httpx

from pydantic import SecretStr, ValidationError

from backend.gateway.providers.base import (
    BaseLLMProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


class InvalidProviderResponseError(Exception):
    """Provider returned an invalid completion response."""


class OpenAICompatibleProvider(BaseLLMProvider):
    """Shared adapter for OpenAI-compatible chat APIs."""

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

        return {
            "model": self.model_name,

            "messages": [
                message.model_dump(exclude_none=True)
                for message in request.messages
            ],

            "temperature": request.temperature,

            "max_completion_tokens": request.max_tokens,

            "stream": False,
        }

    def build_headers(self) -> dict[str, str]:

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