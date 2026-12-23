import json

import httpx
import pytest

from pydantic import SecretStr

from backend.gateway.providers.openrouter_provider import (
    OpenRouterProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)


pytestmark = pytest.mark.anyio


def make_request():

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello OpenRouter",
            }
        ],
        max_tokens=256,
    )


def valid_response():

    return {
        "id": "chatcmpl-openrouter-test",
        "object": "chat.completion",
        "created": 1798000000,
        "model": "example/free-model:free",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "OpenRouter works",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 20,
            "completion_tokens": 10,
            "total_tokens": 30,
        },
    }


async def test_openrouter_success():

    async def handler(request):

        assert str(request.url) == (
            "https://openrouter.ai"
            "/api/v1/chat/completions"
        )

        assert request.headers["Authorization"] == (
            "Bearer test-key"
        )

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            make_request()
        )

    assert result.choices[0].message.content == (
        "OpenRouter works"
    )

    assert result.usage.total_tokens == 30


async def test_openrouter_payload():

    async def handler(request):

        payload = json.loads(request.content)

        assert payload["model"] == "openrouter/free"

        assert payload["max_tokens"] == 256

        assert "max_completion_tokens" not in payload

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        await provider.chat_completion(
            make_request()
        )


async def test_openrouter_actual_model_preserved():

    async def handler(request):

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            make_request()
        )

    assert result.model == "example/free-model:free"


async def test_openrouter_paid_model_rejected():

    async with httpx.AsyncClient() as client:

        with pytest.raises(ValueError):

            OpenRouterProvider(
                client=client,
                api_key=SecretStr("test-key"),
                model_name="example/paid-model",
            )


async def test_openrouter_specific_free_model():

    async with httpx.AsyncClient() as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=SecretStr("test-key"),
            model_name="example/model:free",
        )

        assert provider.model_name == (
            "example/model:free"
        )


async def test_openrouter_missing_key():

    async with httpx.AsyncClient() as client:

        with pytest.raises(ValueError):

            OpenRouterProvider(
                client=client,
                api_key=SecretStr(""),
            )


@pytest.mark.parametrize(
    "status_code",
    [401, 402, 429, 500, 503],
)
async def test_openrouter_http_errors(status_code):

    async def handler(request):

        return httpx.Response(
            status_code,
            json={
                "error": {
                    "code": status_code,
                    "message": "Simulated error",
                }
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(httpx.HTTPStatusError) as exc:

            await provider.chat_completion(
                make_request()
            )

    assert exc.value.response.status_code == status_code