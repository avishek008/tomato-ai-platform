import json

import pytest

from backend.gateway.providers.groq_provider import GroqProvider
from backend.gateway.providers.openrouter_provider import OpenRouterProvider
from backend.gateway.streaming.parser import StreamProtocolError
from backend.gateway.streaming.upstream import normalize_provider_stream


def events():
    base = dict(id="chatcmpl-test", model="liquid/lfm-3-1.7b:free",
                created=1700000000, object="chat.completion.chunk")
    call = dict(index=0, id="call_1", type="function",
                function={"name": "get_order", "arguments": "{}"})
    def event(delta, reason):
        return dict(base, choices=[dict(index=0, delta=delta, finish_reason=reason)])
    first = event({"role": "assistant", "tool_calls": [call]}, None)
    finish = event({"role": "assistant", "content": "", "reasoning": None}, "tool_calls")
    trailer = event({"role": "assistant", "content": ""}, "tool_calls")
    trailer["usage"] = dict(prompt_tokens=10, completion_tokens=3, total_tokens=13)
    return [first, finish, trailer]


async def lines(items, done):
    for item in items:
        yield "data: " + json.dumps(item)
        yield ""
    if done:
        yield "data: [DONE]"
        yield ""


async def read(items, enabled=True, done=True):
    return [chunk async for chunk in normalize_provider_stream(
        lines(items, done), allow_openrouter_usage_trailer=enabled
    )]


@pytest.mark.anyio
async def test_openrouter_emits_one_finish_and_one_usage():
    assert OpenRouterProvider.allow_openrouter_usage_trailer is True
    assert GroqProvider.allow_openrouter_usage_trailer is False
    chunks = await read(events())
    assert len(chunks) == 3
    assert chunks[0].choices[0].delta.tool_calls[0].id == "call_1"
    assert chunks[1].choices[0].finish_reason == "tool_calls"
    assert all(chunk.usage is None for chunk in chunks[:-1])
    assert chunks[-1].choices == []
    assert chunks[-1].usage.total_tokens == 13


@pytest.mark.anyio
@pytest.mark.parametrize("case", [
    "strict", "text", "tool", "reason", "id", "model", "role", "index",
    "missing_usage", "bad_usage", "duplicate", "missing_done", "extra_choice",
    "reasoning", "ordinary_stop",
])
async def test_reject_invalid_trailer(case):
    items = events()
    tail = items[-1]
    choice = tail["choices"][0]
    delta = choice["delta"]
    if case == "text":
        delta["content"] = "extra"
    elif case == "tool":
        delta["tool_calls"] = [{"index": 0}]
    elif case == "reason":
        choice["finish_reason"] = "stop"
    elif case in ("id", "model"):
        tail[case] = "different"
    elif case == "role":
        delta["role"] = "user"
    elif case == "index":
        choice["index"] = 1
    elif case == "missing_usage":
        del tail["usage"]
    elif case == "bad_usage":
        tail["usage"]["total_tokens"] = 1
    elif case == "duplicate":
        items.append(tail)
    elif case == "extra_choice":
        tail["choices"].append(choice)
    elif case == "reasoning":
        delta["reasoning"] = "unexpected"
    elif case == "ordinary_stop":
        items[1]["choices"][0]["finish_reason"] = "stop"
        choice["finish_reason"] = "stop"
    with pytest.raises(StreamProtocolError):
        await read(items, enabled=case != "strict", done=case != "missing_done")
