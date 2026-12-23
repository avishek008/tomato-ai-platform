import httpx

from pydantic import SecretStr

from backend.gateway.providers.openai_compatible import (
    OpenAICompatibleProvider,
)


class GroqProvider(OpenAICompatibleProvider):

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        model_name: str = "openai/gpt-oss-20b",
    ):

        super().__init__(
            client=client,
            endpoint=(
                "https://api.groq.com"
                "/openai/v1/chat/completions"
            ),
            api_key=api_key,
            model_name=model_name,
        )