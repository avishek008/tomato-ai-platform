import json

from copy import deepcopy

import httpx
import pytest

from pydantic import SecretStr, ValidationError

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.groq_provider import (
    GroqProvider,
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

from backend.gateway.streaming.schemas import (
    StreamToolCallDelta,
)

from backend.gateway.streaming.upstream import (
    ToolIndexNormalizer,
)

from backend.gateway.tools.accumulator import (
    ToolCallAccumulator,
)


def make_call():

    return {
        "id": "call_001",
        "type": "function",
        "function": {
            "name": "get_order",
            "arguments": '{"order_id":"ORD-1001"}',
        },
    }


def make_delta():

    return {
        "tool_calls": [
            make_call()
        ]
    }


def compatible_normalizer():

    return ToolIndexNormalizer(
        allow_missing_index=True
    )


def test_gemini_compatibility_enabled():

    assert GeminiProvider.allow_missing_tool_index is True


def test_groq_compatibility_disabled():

    assert GroqProvider.allow_missing_tool_index is False


def test_internal_schema_requires_index():

    with pytest.raises(ValidationError):

        StreamToolCallDelta.model_validate(
            make_call()
        )


def test_missing_index_normalized():

    result = compatible_normalizer().normalize(
        make_delta()
    )

    assert result["tool_calls"][0]["index"] == 0


def test_explicit_index_preserved():

    delta = make_delta()

    delta["tool_calls"][0]["index"] = 3

    result = compatible_normalizer().normalize(
        delta
    )

    assert result["tool_calls"][0]["index"] == 3


def test_original_delta_unchanged():

    delta = make_delta()

    original = deepcopy(delta)

    compatible_normalizer().normalize(delta)

    assert delta == original


def test_strict_provider_rejects_missing_index():

    with pytest.raises(StreamProtocolError):

        ToolIndexNormalizer().normalize(
            make_delta()
        )


def test_multiple_missing_indexes_rejected():

    delta = make_delta()

    second = make_call()

    second["id"] = "call_002"

    delta["tool_calls"].append(second)

    with pytest.raises(StreamProtocolError):

        compatible_normalizer().normalize(
            delta
        )


def test_mixed_indexes_rejected():

    delta = make_delta()

    second = make_call()

    second["id"] = "call_002"

    second["index"] = 1

    delta["tool_calls"].append(second)

    with pytest.raises(StreamProtocolError):

        compatible_normalizer().normalize(
            delta
        )


def test_explicit_then_implicit_rejected():

    normalizer = compatible_normalizer()

    delta = make_delta()

    delta["tool_calls"][0]["index"] = 0

    normalizer.normalize(delta)

    with pytest.raises(StreamProtocolError):

        normalizer.normalize(make_delta())


def test_repeated_implicit_call_rejected():

    normalizer = compatible_normalizer()

    normalizer.normalize(make_delta())

    with pytest.raises(StreamProtocolError):

        normalizer.normalize(make_delta())


def test_explicit_after_implicit_rejected():

    normalizer = compatible_normalizer()

    normalizer.normalize(make_delta())

    second = make_delta()

    second["tool_calls"][0]["index"] = 1

    with pytest.raises(StreamProtocolError):

        normalizer.normalize(second)


def test_missing_call_id_rejected():

    delta = make_delta()

    del delta["tool_calls"][0]["id"]

    with pytest.raises(StreamProtocolError):

        compatible_normalizer().normalize(
            delta
        )


def test_missing_function_name_rejected():

    delta = make_delta()

    del delta["tool_calls"][0]["function"]["name"]

    with pytest.raises(StreamProtocolError):

        compatible_normalizer().normalize(
            delta
        )


def test_incomplete_arguments_rejected():

    delta = make_delta()

    delta["tool_calls"][0]["function"][
        "arguments"
    ] = '{"order_id":'

    with pytest.raises(StreamProtocolError):

        compatible_normalizer().normalize(
            delta
        )


def test_metadata_preserved():

    delta = make_delta()

    metadata = {
        "google": {
            "thought_signature": "test-signature"
        }
    }

    delta["tool_calls"][0]["extra_content"] = metadata

    result = compatible_normalizer().normalize(
        delta
    )

    assert (
        result["tool_calls"][0]["extra_content"]
        == metadata
    )


def test_text_delta_unchanged():

    delta = {
        "content": "Hello Tomato AI"
    }

    result = compatible_normalizer().normalize(
        delta
    )

    assert result == delta


def test_normalizer_isolation():

    first = compatible_normalizer()

    second = compatible_normalizer()

    first.normalize(make_delta())

    result = second.normalize(make_delta())

    assert result["tool_calls"][0]["index"] == 0


def test_normalized_call_assembles():

    delta = compatible_normalizer().normalize(
        make_delta()
    )

    accumulator = ToolCallAccumulator()

    accumulator.add(
        StreamToolCallDelta.model_validate(
            delta["tool_calls"][0]
        )
    )

    calls = accumulator.finalize()

    assert len(calls) == 1

    assert calls[0].id == "call_001"

    assert calls[0].function.name == "get_order"

    assert calls[0].function.parsed_arguments() == {
        "order_id": "ORD-1001"
    }


def make_provider_stream():

    base = {
        "id": "chatcmpl-gemini-test",
        "object": "chat.completion.chunk",
        "created": 1700000000,
        "model": "gemini-3.1-flash-lite",
    }

    events = [
        {
            **base,
            "choices": [
                {
                    "index": 0,
                    "delta": make_delta(),
                    "finish_reason": None,
                }
            ],
        },
        {
            **base,
            "choices": [
                {
                    "index": 0,
                    "delta": {},
                    "finish_reason": "tool_calls",
                }
            ],
        },
        {
            **base,
            "choices": [],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
            },
        },
    ]

    return "".join(
        f"data: {json.dumps(event)}\n\n"
        for event in events
    ) + "data: [DONE]\n\n"


def make_request():

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Check order ORD-1001",
            }
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "get_order",
                    "description": "Get order details",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "order_id": {
                                "type": "string"
                            }
                        },
                        "required": ["order_id"],
                    },
                },
            }
        ],
        tool_choice="auto",
        stream=True,
    )


def mock_transport():

    def handler(request):

        return httpx.Response(
            200,
            headers={
                "Content-Type": "text/event-stream"
            },
            content=make_provider_stream().encode(),
        )

    return httpx.MockTransport(handler)


@pytest.mark.anyio
async def test_gemini_adapter_normalizes_stream():

    async with httpx.AsyncClient(
        transport=mock_transport(),
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        chunks = [
            chunk
            async for chunk in provider.stream_chat_completion(
                make_request()
            )
        ]

    assert len(chunks) == 3

    tool = chunks[0].choices[0].delta.tool_calls[0]

    assert tool.index == 0

    assert tool.id == "call_001"

    assert tool.function.name == "get_order"

    assert (
        chunks[1].choices[0].finish_reason
        == "tool_calls"
    )

    assert chunks[2].usage.total_tokens == 120


@pytest.mark.anyio
async def test_groq_adapter_remains_strict():

    async with httpx.AsyncClient(
        transport=mock_transport(),
    ) as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        with pytest.raises(
            InvalidProviderResponseError
        ):

            async for _ in provider.stream_chat_completion(
                make_request()
            ):

                pass