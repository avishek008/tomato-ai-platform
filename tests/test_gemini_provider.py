import json

import httpx
import pytest

from pydantic import SecretStr

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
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
                "content": "Hello Gemini",
            }
        ],
        max_tokens=256,
        temperature=0.3,
    )


def valid_response():

    return {
        "id": "chatcmpl-gemini-test",
        "object": "chat.completion",
        "created": 1798000000,
        "model": "gemini-3.1-flash-lite",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": (
                        "Tomato AI Gemini integration works"
                    ),
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 5,
            "total_tokens": 17,
        },
    }


async def test_gemini_success():

    async def handler(request):

        assert str(request.url) == (
            "https://generativelanguage.googleapis.com"
            "/v1beta/openai/chat/completions"
        )

        assert request.method == "POST"

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            make_request()
        )

    assert result.model == "gemini-3.1-flash-lite"

    assert result.choices[0].message.content == (
        "Tomato AI Gemini integration works"
    )


async def test_gemini_payload_translation():

    async def handler(request):

        payload = json.loads(request.content)

        assert payload["model"] == (
            "gemini-3.1-flash-lite"
        )

        assert payload["max_tokens"] == 256

        assert "max_completion_tokens" not in payload

        assert payload["temperature"] == 0.3

        assert payload["stream"] is False

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        await provider.chat_completion(
            make_request()
        )


async def test_gemini_usage_preserved():

    async def handler(request):

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            make_request()
        )

    assert result.usage.prompt_tokens == 12
    assert result.usage.completion_tokens == 5
    assert result.usage.total_tokens == 17


async def test_gemini_authorization():

    async def handler(request):

        assert request.headers["Authorization"] == (
            "Bearer test-gemini-key"
        )

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-gemini-key"),
        )

        await provider.chat_completion(
            make_request()
        )


@pytest.mark.parametrize(
    "status_code",
    [400, 401, 403, 429, 500, 503],
)
async def test_gemini_http_errors(status_code):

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

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(httpx.HTTPStatusError) as exc:

            await provider.chat_completion(
                make_request()
            )

    assert exc.value.response.status_code == status_code


async def test_gemini_custom_model():

    async with httpx.AsyncClient() as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
            model_name="custom-gemini-model",
        )

        assert provider.model_name == (
            "custom-gemini-model"
        )


async def test_gemini_missing_key():

    async with httpx.AsyncClient() as client:

        with pytest.raises(ValueError):

            GeminiProvider(
                client=client,
                api_key=SecretStr(""),
            )