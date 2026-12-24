import pytest

from backend.gateway.streaming.parser import (
    StreamProtocolError,
    StreamProviderError,
    parse_provider_stream,
    parse_sse_events,
)


pytestmark = pytest.mark.anyio


async def make_lines(lines):

    for line in lines:
        yield line


async def collect_events(lines, **kwargs):

    return [
        event
        async for event in parse_sse_events(
            make_lines(lines),
            **kwargs,
        )
    ]


async def collect_payloads(lines, **kwargs):

    return [
        payload
        async for payload in parse_provider_stream(
            make_lines(lines),
            **kwargs,
        )
    ]


async def test_single_event():

    events = await collect_events([
        "data: Hello",
        "",
    ])

    assert events == ["Hello"]


async def test_multiple_events():

    events = await collect_events([
        "data: Hello",
        "",
        "data: World",
        "",
    ])

    assert events == ["Hello", "World"]


async def test_multiline_event():

    events = await collect_events([
        "data: First",
        "data: Second",
        "",
    ])

    assert events == ["First\nSecond"]


async def test_heartbeat_ignored():

    events = await collect_events([
        ": heartbeat",
        "",
        "data: Hello",
        "",
    ])

    assert events == ["Hello"]


async def test_non_data_fields_ignored():

    events = await collect_events([
        "id: 123",
        "event: message",
        "retry: 1000",
        "data: Hello",
        "",
    ])

    assert events == ["Hello"]


async def test_unicode_event():

    events = await collect_events([
        "data: नमस्ते 🍅",
        "",
    ])

    assert events == ["नमस्ते 🍅"]


async def test_optional_space():

    events = await collect_events([
        "data:Hello",
        "",
    ])

    assert events == ["Hello"]


async def test_crlf_lines():

    events = await collect_events([
        "data: Hello\r\n",
        "\r\n",
    ])

    assert events == ["Hello"]


async def test_utf8_bom():

    events = await collect_events([
        "\ufeffdata: Hello",
        "",
    ])

    assert events == ["Hello"]


async def test_provider_json():

    payloads = await collect_payloads([
        'data: {"content":"Hello"}',
        "",
        "data: [DONE]",
        "",
    ])

    assert payloads == [
        {"content": "Hello"}
    ]


async def test_done_terminates_stream():

    payloads = await collect_payloads([
        "data: [DONE]",
        "",
        'data: {"content":"ignored"}',
        "",
    ])

    assert payloads == []


async def test_invalid_json_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_payloads([
            "data: invalid-json",
            "",
        ])


async def test_non_object_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_payloads([
            "data: [1,2,3]",
            "",
        ])


async def test_provider_error_detected():

    with pytest.raises(StreamProviderError):

        await collect_payloads([
            'data: {"error":{"message":"failure"}}',
            "",
        ])


async def test_missing_done_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_payloads([
            'data: {"content":"Hello"}',
            "",
        ])


async def test_incomplete_event_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_events([
            "data: unfinished",
        ])


async def test_oversized_event_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_events(
            [
                "data: " + ("x" * 200),
                "",
            ],
            max_event_bytes=100,
        )


async def test_multiline_size_limit():

    with pytest.raises(StreamProtocolError):

        await collect_events(
            [
                "data: " + ("x" * 60),
                "data: " + ("y" * 60),
                "",
            ],
            max_event_bytes=100,
        )


@pytest.mark.parametrize(
    "value",
    [0, -1, True, 1.5],
)
async def test_invalid_event_size(value):

    with pytest.raises(ValueError):

        await collect_events(
            ["data: Hello", ""],
            max_event_bytes=value,
        )


async def test_empty_stream_rejected():

    with pytest.raises(StreamProtocolError):

        await collect_payloads([])


async def test_empty_data_event():

    events = await collect_events([
        "data:",
        "",
    ])

    assert events == [""]