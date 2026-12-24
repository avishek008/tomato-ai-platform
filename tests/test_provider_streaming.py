import json

import httpx
import pytest

from pydantic import SecretStr

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)

from backend.gateway.streaming.parser import (
    StreamProtocolError,
)

from backend.gateway.streaming.upstream import (
    bounded_stream_lines,
)


pytestmark = pytest.mark.anyio


def make_request():

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello",
            }
        ],
        max_tokens=100,
        stream=True,
    )


def make_chunk(
    content=None,
    finish_reason=None,
):

    delta = {}

    if content is not None:

        delta["content"] = content

    return {
        "id": "chatcmpl-test",
        "object": "chat.completion.chunk",
        "created": 1700000000,
        "model": "test-model",
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish_reason,
            }
        ],
    }


def make_usage():

    return {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
    }


def make_stream(
    events,
    done=True,
):

    result = ""

    for event in events:

        result += (
            "data: "
            + json.dumps(event)
            + "\n\n"
        )

    if done:

        result += "data: [DONE]\n\n"

    return result.encode("utf-8")


def valid_events():

    return [
        make_chunk("Hello"),
        make_chunk(" world"),
        make_chunk(finish_reason="stop"),
        {
            "choices": [],
            "usage": make_usage(),
        },
    ]


async def collect_stream(
    provider,
    request=None,
):

    if request is None:

        request = make_request()

    return [
        chunk
        async for chunk in (
            provider.stream_chat_completion(
                request
            )
        )
    ]


def create_client(
    body,
    status=200,
    content_type="text/event-stream",
):

    def handler(request):

        return httpx.Response(
            status,
            headers={
                "content-type": content_type
            },
            content=body,
            request=request,
        )

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize(
    "provider_class",
    [GroqProvider, GeminiProvider],
)
async def test_provider_streaming(provider_class):

    async with create_client(
        make_stream(valid_events())
    ) as client:

        provider = provider_class(
            client=client,
            api_key=SecretStr("test-key"),
        )

        chunks = await collect_stream(provider)

        assert len(chunks) == 4

        assert (
            chunks[0].choices[0].delta.content
            == "Hello"
        )

        assert (
            chunks[1].choices[0].delta.content
            == " world"
        )

        assert (
            chunks[2].choices[0].finish_reason
            == "stop"
        )

        assert chunks[3].usage.total_tokens == 15


async def test_groq_stream_payload():

    async with create_client(b"") as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        payload = provider.build_stream_payload(
            make_request()
        )

        assert payload["stream"] is True

        assert payload["max_completion_tokens"] == 100

        assert payload["stream_options"] == {
            "include_usage": True
        }


async def test_gemini_stream_payload():

    async with create_client(b"") as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        payload = provider.build_stream_payload(
            make_request()
        )

        assert payload["stream"] is True

        assert payload["max_tokens"] == 100

        assert "max_completion_tokens" not in payload


async def test_usage_emitted_once():

    events = valid_events()

    events[0]["usage"] = make_usage()

    events[1]["usage"] = make_usage()

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        chunks = await collect_stream(provider)

        usage_chunks = [
            chunk
            for chunk in chunks
            if chunk.usage is not None
        ]

        assert len(usage_chunks) == 1

        assert usage_chunks[0].usage.total_tokens == 15


async def test_groq_specific_usage():

    events = [
        make_chunk("Hello"),
        make_chunk(finish_reason="stop"),
    ]

    events[-1]["x_groq"] = {
        "usage": make_usage()
    }

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        chunks = await collect_stream(provider)

        assert chunks[-1].usage.total_tokens == 15


async def test_missing_usage_rejected():

    events = [
        make_chunk("Hello"),
        make_chunk(finish_reason="stop"),
    ]

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_inconsistent_usage_rejected():

    events = valid_events()

    events[-1]["usage"]["total_tokens"] = 999

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_missing_finish_reason():

    events = [
        make_chunk("Hello"),
        {
            "choices": [],
            "usage": make_usage(),
        },
    ]

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_missing_done_marker():

    async with create_client(
        make_stream(
            valid_events(),
            done=False,
        )
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_invalid_content_type():

    async with create_client(
        b"{}",
        content_type="application/json",
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_invalid_stream_json():

    async with create_client(
        b"data: invalid-json\n\n"
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


@pytest.mark.parametrize(
    "status",
    [400, 401, 403, 429, 500, 502, 503, 504],
)
async def test_stream_http_errors(status):

    async with create_client(
        b"{}",
        status=status,
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            httpx.HTTPStatusError
        ) as error:

            await collect_stream(provider)

        assert (
            error.value.response.status_code
            == status
        )


async def test_stream_false_rejected():

    async with create_client(b"") as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        request = make_request().model_copy(
            update={"stream": False}
        )

        with pytest.raises(ValueError):

            await collect_stream(
                provider,
                request,
            )


async def test_stream_identity_change_rejected():

    events = valid_events()

    events[1]["id"] = "different-id"

    async with create_client(
        make_stream(events)
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            await collect_stream(provider)


async def test_split_unicode_bytes():

    data = "data: नमस्ते 🍅\n\n".encode("utf-8")

    async def chunks():

        for value in data:

            yield bytes([value])

    lines = [
        line
        async for line in bounded_stream_lines(
            chunks()
        )
    ]

    assert lines == [
        "data: नमस्ते 🍅",
        "",
    ]


async def test_oversized_unterminated_line():

    async def chunks():

        yield b"x" * 200

    with pytest.raises(StreamProtocolError):

        async for _ in bounded_stream_lines(
            chunks(),
            max_line_bytes=100,
        ):
            pass


async def test_invalid_utf8_rejected():

    async def chunks():

        yield b"data: \xff\n\n"

    with pytest.raises(StreamProtocolError):

        async for _ in bounded_stream_lines(
            chunks()
        ):
            pass