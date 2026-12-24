"""Regression cases for the provider boundary. No live calls."""
import json

import pytest

from backend.gateway.streaming.parser import StreamProtocolError
from backend.gateway.streaming.upstream import normalize_provider_stream

pytestmark = pytest.mark.anyio


def tool_delta(arguments="{}", *, indexed=False):
    call = {
        "id": "call_001",
        "type": "function",
        "function": {"name": "get_order", "arguments": arguments},
        "extra_content": {"google": {"thought_signature": "test-signature"}},
    }
    if indexed:
        call["index"] = 0
    return {"tool_calls": [call]}


async def lines_for(delta, reason, same_chunk=False):
    base = {
        "id": "chatcmpl-test",
        "object": "chat.completion.chunk",
        "model": "gemini-3.1-flash-lite",
        "created": 1700000000,
    }
    parts = [(delta, reason)] if same_chunk else [(delta, None), ({}, reason)]
    for part, finish in parts:
        choice = {"index": 0, "delta": part, "finish_reason": finish}
        yield "data: " + json.dumps({**base, "choices": [choice]})
        yield ""
    usage = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    yield "data: " + json.dumps({**base, "choices": [], "usage": usage})
    yield ""
    yield "data: [DONE]"
    yield ""


async def collect(delta, reason, *, enabled=True, same_chunk=False):
    return [
        chunk async for chunk in normalize_provider_stream(
            lines_for(delta, reason, same_chunk),
            allow_missing_tool_index=enabled,
        )
    ]


@pytest.mark.parametrize("same_chunk", [True, False])
async def test_complete_implicit_stop(same_chunk):
    chunks = await collect(tool_delta(), "stop", same_chunk=same_chunk)
    call = chunks[0].choices[0].delta.tool_calls[0]
    assert call.index == 0
    assert call.extra_content["google"]["thought_signature"] == "test-signature"
    assert chunks[-2].choices[0].finish_reason == "tool_calls"
    assert all(chunk.usage is None for chunk in chunks[:-1])
    assert chunks[-1].choices == []
    assert chunks[-1].usage.total_tokens == 10


@pytest.mark.parametrize("reason", ["length", "content_filter", "tool_calls"])
async def test_other_reasons_preserved(reason):
    chunks = await collect(tool_delta(), reason)
    assert chunks[-2].choices[0].finish_reason == reason


async def test_text_stop_preserved():
    chunks = await collect({"content": "hello"}, "stop")
    assert chunks[-2].choices[0].finish_reason == "stop"


@pytest.mark.parametrize("enabled", [True, False])
async def test_explicit_index_stop_unchanged(enabled):
    chunks = await collect(tool_delta(indexed=True), "stop", enabled=enabled)
    assert chunks[-2].choices[0].finish_reason == "stop"


async def test_strict_provider_rejects_unindexed_call():
    with pytest.raises(StreamProtocolError):
        await collect(tool_delta(), "stop", enabled=False)


async def test_incomplete_call_never_normalized():
    with pytest.raises(StreamProtocolError):
        await collect(tool_delta('{"id":'), "stop")
