import json

import pytest

from backend.gateway.streaming.parser import StreamProtocolError
from backend.gateway.streaming.upstream import normalize_provider_stream


async def text_stream(case):
    base = dict(id="chatcmpl-text", model="liquid/lfm-3-1.7b:free",
                created=1700000000, object="chat.completion.chunk")

    def event(delta, reason):
        return dict(base, choices=[dict(index=0, delta=delta, finish_reason=reason)])

    first = event({"role": "assistant", "content": "OK"}, None)
    stop = event({"content": ""}, "stop")
    tail = event({"role": "assistant", "content": ""}, "stop")
    tail["usage"] = dict(prompt_tokens=10, completion_tokens=3, total_tokens=13)
    choice = tail["choices"][0]
    delta = choice["delta"]
    if case == "nulls":
        delta.update(reasoning=None, reasoning_details=[], tool_calls=None)
    if case == "text":
        delta["content"] = "extra"
    if case == "tools":
        delta["tool_calls"] = [{"index": 0}]
    if case == "reasoning":
        delta["reasoning"] = "extra"
    if case == "mismatch":
        choice["finish_reason"] = "tool_calls"
    if case in ("id", "model"):
        tail[case] = "changed"
    if case == "no_usage":
        del tail["usage"]
    if case == "bad_usage":
        tail["usage"]["total_tokens"] = 2
    for item in [first, stop, tail] + ([tail] if case == "double" else []):
        yield "data: " + json.dumps(item)
        yield ""
    if case != "no_done":
        yield "data: [DONE]"
        yield ""


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["ok", "nulls", "strict", "no_usage", "bad_usage",
                                  "no_done", "double", "id", "model", "text",
                                  "tools", "reasoning", "mismatch"])
async def test_openrouter_text_usage(case):
    stream = normalize_provider_stream(text_stream(case),
                                       allow_openrouter_usage_trailer=case != "strict")
    if case not in ("ok", "nulls"):
        with pytest.raises(StreamProtocolError):
            async for _ in stream:
                pass
        return
    chunks = [chunk async for chunk in stream]
    assert len(chunks) == 3
    assert chunks[0].choices[0].delta.content == "OK"
    assert chunks[1].choices[0].finish_reason == "stop"
    assert chunks[-1].choices == []
    assert chunks[-1].usage.total_tokens == 13
