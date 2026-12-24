import httpx

from pydantic import SecretStr

from backend.gateway.providers.openai_compatible import (
    OpenAICompatibleProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)


class GeminiProvider(OpenAICompatibleProvider):
    """Google Gemini through its OpenAI-compatible API."""

    # Gemini may omit the streaming tool index
    # when returning a complete function call.
    allow_missing_tool_index: bool = True

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        model_name: str = "gemini-3.1-flash-lite",
    ):

        super().__init__(
            client=client,
            endpoint=(
                "https://generativelanguage.googleapis.com"
                "/v1beta/openai/chat/completions"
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