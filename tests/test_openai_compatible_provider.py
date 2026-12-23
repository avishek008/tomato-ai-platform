import json

import httpx
import pytest

from pydantic import SecretStr

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.openai_provider import (
    OpenAIProvider,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
    OpenAICompatibleProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


@pytest.fixture
def chat_request():

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello Tomato AI",
            }
        ],
        max_tokens=128,
        temperature=0.7,
    )


def valid_response(model="gpt-4.1-mini"):

    return {
        "id": "chatcmpl-test-123",
        "object": "chat.completion",
        "created": 1798000000,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "Tomato AI Gateway is working",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 82,
            "completion_tokens": 218,
            "total_tokens": 300,
        },
    }


@pytest.mark.anyio
async def test_openai_completion(chat_request):

    async def handler(request):

        assert str(request.url) == (
            "https://api.openai.com/v1/chat/completions"
        )

        return httpx.Response(
            200,
            json=valid_response(),
        )

    transport = httpx.MockTransport(handler)

    async with httpx.AsyncClient(
        transport=transport
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            chat_request
        )

    assert isinstance(result, ChatCompletionResponse)

    assert result.model == "gpt-4.1-mini"

    assert result.choices[0].message.content == (
        "Tomato AI Gateway is working"
    )


@pytest.mark.anyio
async def test_groq_completion(chat_request):

    async def handler(request):

        assert str(request.url) == (
            "https://api.groq.com/openai/v1/chat/completions"
        )

        return httpx.Response(
            200,
            json=valid_response(
                "openai/gpt-oss-20b"
            ),
        )

    transport = httpx.MockTransport(handler)

    async with httpx.AsyncClient(
        transport=transport
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = await provider.chat_completion(
            chat_request
        )

    assert result.model == "openai/gpt-oss-20b"

    assert result.usage.total_tokens == 300


@pytest.mark.anyio
async def test_authorization_header(chat_request):

    async def handler(request):

        assert request.headers["Authorization"] == (
            "Bearer test-provider-key"
        )

        assert request.headers["Content-Type"] == (
            "application/json"
        )

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-provider-key"),
        )

        await provider.chat_completion(
            chat_request
        )


@pytest.mark.anyio
async def test_request_payload_translation(chat_request):

    async def handler(request):

        payload = json.loads(request.content)

        assert payload["model"] == "gpt-4.1-mini"

        assert payload["max_completion_tokens"] == 128

        assert payload["temperature"] == 0.7

        assert payload["stream"] is False

        assert "max_tokens" not in payload

        assert payload["messages"] == [
            {
                "role": "user",
                "content": "Hello Tomato AI",
            }
        ]

        return httpx.Response(
            200,
            json=valid_response(),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        await provider.chat_completion(
            chat_request
        )


@pytest.mark.anyio
async def test_provider_usage_preserved(chat_request):

    async def handler(request):

        return httpx.Response(
            200,
            json=valid_response(
                "openai/gpt-oss-20b"
            ),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        request = chat_request.model_copy(
            update={"max_tokens": 256}
        )

        result = await provider.chat_completion(
            request
        )

    assert result.usage.prompt_tokens == 82
    assert result.usage.completion_tokens == 218
    assert result.usage.total_tokens == 300


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status_code",
    [400, 401, 403, 429, 500, 502, 503, 504],
)
async def test_http_errors_propagate(
    chat_request,
    status_code,
):

    async def handler(request):

        return httpx.Response(
            status_code,
            json={
                "error": {
                    "message": "Simulated provider error"
                }
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            httpx.HTTPStatusError
        ) as error:

            await provider.chat_completion(
                chat_request
            )

    assert error.value.response.status_code == (
        status_code
    )


@pytest.mark.anyio
async def test_provider_timeout(chat_request):

    async def handler(request):

        raise httpx.ReadTimeout(
            "Simulated timeout",
            request=request,
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(httpx.ReadTimeout):

            await provider.chat_completion(
                chat_request
            )


@pytest.mark.anyio
async def test_invalid_json_response(chat_request):

    async def handler(request):

        return httpx.Response(
            200,
            content=b"invalid-json",
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await provider.chat_completion(
                chat_request
            )


@pytest.mark.anyio
async def test_missing_usage_rejected(chat_request):

    async def handler(request):

        data = valid_response()

        del data["usage"]

        return httpx.Response(
            200,
            json=data,
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await provider.chat_completion(
                chat_request
            )


@pytest.mark.anyio
async def test_invalid_token_usage_rejected(
    chat_request,
):

    async def handler(request):

        data = valid_response()

        data["usage"]["total_tokens"] = 999

        return httpx.Response(
            200,
            json=data,
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await provider.chat_completion(
                chat_request
            )


@pytest.mark.anyio
async def test_missing_api_key_rejected():

    async with httpx.AsyncClient() as client:

        with pytest.raises(ValueError):

            OpenAIProvider(
                client=client,
                api_key=SecretStr(""),
            )


@pytest.mark.anyio
async def test_empty_model_rejected():

    async with httpx.AsyncClient() as client:

        with pytest.raises(ValueError):

            OpenAICompatibleProvider(
                client=client,
                endpoint="https://example.com",
                api_key=SecretStr("test-key"),
                model_name="",
            )


@pytest.mark.anyio
async def test_streaming_requires_separate_interface(
    chat_request,
):

    async def handler(request):

        raise AssertionError(
            "Streaming must not reach this transport"
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        streaming_request = chat_request.model_copy(
            update={"stream": True}
        )

        with pytest.raises(NotImplementedError):

            await provider.chat_completion(
                streaming_request
            )


@pytest.mark.anyio
async def test_custom_model_configuration(
    chat_request,
):

    async def handler(request):

        payload = json.loads(request.content)

        assert payload["model"] == "custom-model"

        return httpx.Response(
            200,
            json=valid_response("custom-model"),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = OpenAIProvider(
            client=client,
            api_key=SecretStr("test-key"),
            model_name="custom-model",
        )

        result = await provider.chat_completion(
            chat_request
        )

    assert result.model == "custom-model"