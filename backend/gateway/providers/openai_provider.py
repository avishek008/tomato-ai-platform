import httpx

from pydantic import SecretStr

from backend.gateway.providers.openai_compatible import (
    OpenAICompatibleProvider,
)


class OpenAIProvider(OpenAICompatibleProvider):

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        api_key: SecretStr,
        model_name: str = "gpt-4.1-mini",
    ):

        super().__init__(
            client=client,
            endpoint=(
                "https://api.openai.com"
                "/v1/chat/completions"
            ),
            api_key=api_key,
            model_name=model_name,
        )