import json

import pytest

from pydantic import ValidationError

from backend.gateway.schemas import TokenUsage

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
    StreamChoice,
    StreamDelta,
)

from backend.gateway.streaming.sse import (
    SSE_HEADERS,
    SSE_MEDIA_TYPE,
    encode_sse_chunk,
    encode_sse_done,
    encode_sse_error,
)


def make_chunk(
    content="Hello",
):

    return ChatCompletionChunk(
        id="chatcmpl-test",
        created=1700000000,
        model="mock-model",
        choices=[
            StreamChoice(
                delta=StreamDelta(
                    content=content
                )
            )
        ],
    )


def decode_event(event):

    assert event.startswith(b"data: ")

    assert event.endswith(b"\n\n")

    return json.loads(
        event[6:-2].decode("utf-8")
    )


def test_stream_chunk_object():

    chunk = make_chunk()

    assert chunk.object == (
        "chat.completion.chunk"
    )


def test_sse_returns_bytes():

    assert isinstance(
        encode_sse_chunk(make_chunk()),
        bytes,
    )


def test_sse_content():

    payload = decode_event(
        encode_sse_chunk(make_chunk())
    )

    assert (
        payload["choices"][0]["delta"]["content"]
        == "Hello"
    )


def test_assistant_role_chunk():

    chunk = make_chunk()

    chunk.choices[0].delta = StreamDelta(
        role="assistant"
    )

    payload = decode_event(
        encode_sse_chunk(chunk)
    )

    assert payload["choices"][0]["delta"] == {
        "role": "assistant"
    }


def test_null_finish_reason_preserved():

    payload = decode_event(
        encode_sse_chunk(make_chunk())
    )

    assert (
        payload["choices"][0]["finish_reason"]
        is None
    )


def test_empty_delta():

    chunk = make_chunk()

    chunk.choices[0].delta = StreamDelta()

    chunk.choices[0].finish_reason = "stop"

    payload = decode_event(
        encode_sse_chunk(chunk)
    )

    assert payload["choices"][0]["delta"] == {}

    assert (
        payload["choices"][0]["finish_reason"]
        == "stop"
    )


def test_unicode_content():

    text = "नमस्ते दुनिया 🍅"

    payload = decode_event(
        encode_sse_chunk(
            make_chunk(text)
        )
    )

    assert (
        payload["choices"][0]["delta"]["content"]
        == text
    )


def test_newline_content():

    text = "First line\nSecond line"

    event = encode_sse_chunk(
        make_chunk(text)
    )

    payload = decode_event(event)

    assert event.count(b"\n\n") == 1

    assert (
        payload["choices"][0]["delta"]["content"]
        == text
    )


def test_sse_event_injection_prevented():

    text = "Hello\n\ndata: [DONE]\n\n"

    event = encode_sse_chunk(
        make_chunk(text)
    )

    assert event.count(b"\n\n") == 1

    payload = decode_event(event)

    assert (
        payload["choices"][0]["delta"]["content"]
        == text
    )


def test_usage_chunk():

    chunk = ChatCompletionChunk(
        id="chatcmpl-test",
        created=1700000000,
        model="mock-model",
        choices=[],
        usage=TokenUsage(
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
        ),
    )

    payload = decode_event(
        encode_sse_chunk(chunk)
    )

    assert payload["choices"] == []

    assert payload["usage"]["total_tokens"] == 15


def test_usage_omitted_when_missing():

    payload = decode_event(
        encode_sse_chunk(make_chunk())
    )

    assert "usage" not in payload


def test_done_event():

    assert encode_sse_done() == (
        b"data: [DONE]\n\n"
    )


def test_error_event():

    payload = decode_event(
        encode_sse_error(
            message="Provider unavailable",
            code="provider_error",
        )
    )

    assert payload["error"]["code"] == (
        "provider_error"
    )

    assert payload["error"]["type"] == (
        "server_error"
    )


def test_media_type():

    assert SSE_MEDIA_TYPE == "text/event-stream"


def test_buffering_disabled():

    assert SSE_HEADERS["X-Accel-Buffering"] == "no"


def test_cache_disabled():

    assert "no-cache" in SSE_HEADERS["Cache-Control"]


def test_negative_choice_index_rejected():

    with pytest.raises(ValidationError):

        StreamChoice(
            index=-1,
            delta=StreamDelta(),
        )


def test_invalid_role_rejected():

    with pytest.raises(ValidationError):

        StreamDelta(
            role="user"
        )


def test_invalid_finish_reason_rejected():

    with pytest.raises(ValidationError):

        StreamChoice(
            delta=StreamDelta(),
            finish_reason="invalid",
        )


def test_negative_timestamp_rejected():

    with pytest.raises(ValidationError):

        ChatCompletionChunk(
            id="chatcmpl-test",
            created=-1,
            model="mock-model",
            choices=[],
        )


def test_empty_model_rejected():

    with pytest.raises(ValidationError):

        ChatCompletionChunk(
            id="chatcmpl-test",
            created=1700000000,
            model="",
            choices=[],
        )