import httpx

from pydantic import SecretStr

from backend.gateway.providers.openai_compatible import (
    OpenAICompatibleProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)


class OpenRouterProvider(OpenAICompatibleProvider):
    """OpenRouter adapter restricted to free models."""

    allow_openrouter_usage_trailer: bool = True

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        model_name: str = "openrouter/free",
    ):

        if not (
            model_name == "openrouter/free"
            or model_name.endswith(":free")
        ):
            raise ValueError(
                "Only free OpenRouter models are enabled"
            )

        super().__init__(
            client=client,
            endpoint=(
                "https://openrouter.ai"
                "/api/v1/chat/completions"
            ),
            api_key=api_key,
            model_name=model_name,
        )

    def build_payload(
        self,
        request: ChatCompletionRequest,
    ) -> dict:

        payload = super().build_payload(request)

        payload["max_tokens"] = payload.pop(
            "max_completion_tokens"
        )

        return payload