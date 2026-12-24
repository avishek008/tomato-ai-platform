import json

from uuid import UUID

import pytest

from sqlalchemy import select

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)

from backend.gateway.streaming.upstream import (
    normalize_provider_stream,
)

from backend.gateway.tools.accumulator import (
    ToolCallAccumulator,
)

from backend.gateway.streaming.schemas import (
    StreamToolCallDelta,
)

from backend.shared.models import (
    BudgetReservation,
)


pytestmark = pytest.mark.anyio


CHAT_URL = "/v1/chat/completions"


def make_payload():

    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Check order ORD-1001",
            }
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_order",
                    "description": "Retrieve an order",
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
        "tool_choice": "auto",
        "max_tokens": 512,
        "stream": True,
    }


def make_chunk(
    delta,
    finish_reason=None,
):

    return {
        "id": "chatcmpl-stream-tool",
        "created": 1700000000,
        "object": "chat.completion.chunk",
        "model": "mock-model",
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish_reason,
            }
        ],
    }


def make_tool_events(
    name="get_order",
    arguments='"ORD-1001"}',
):

    return [
        make_chunk({
            "role": "assistant",
        }),

        make_chunk({
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_001",
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": "",
                    },
                }
            ]
        }),

        make_chunk({
            "tool_calls": [
                {
                    "index": 0,
                    "function": {
                        "arguments": '{"order_id":',
                    },
                }
            ]
        }),

        make_chunk({
            "tool_calls": [
                {
                    "index": 0,
                    "function": {
                        "arguments": arguments,
                    },
                }
            ]
        }),

        make_chunk(
            {},
            finish_reason="tool_calls",
        ),

        {
            "choices": [],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
            },
        },
    ]


async def provider_lines(events):

    for event in events:

        yield "data: " + json.dumps(event)

        yield ""

    yield "data: [DONE]"

    yield ""


def install_stream(
    monkeypatch,
    events,
):

    async def fake_stream(request):

        async for chunk in normalize_provider_stream(
            provider_lines(events)
        ):

            yield chunk

    monkeypatch.setattr(
        provider_registry.get("mock-primary"),
        "stream_chat_completion",
        fake_stream,
    )


def parse_events(response):

    events = []

    for line in response.text.splitlines():

        if not line.startswith("data: "):
            continue

        data = line[6:]

        if data == "[DONE]":

            events.append("[DONE]")

        else:

            events.append(json.loads(data))

    return events


async def get_reservations(
    connection,
    response,
):

    request_id = UUID(
        response.headers["X-Tomato-Request-ID"]
    )

    result = await connection.execute(
        select(
            BudgetReservation.__table__
        ).where(
            BudgetReservation.request_id
            == request_id
        )
    )

    return result.mappings().all()


async def test_upstream_tool_deltas():

    chunks = [
        chunk
        async for chunk in normalize_provider_stream(
            provider_lines(make_tool_events())
        )
    ]

    assert all(
        isinstance(chunk, ChatCompletionChunk)
        for chunk in chunks
    )

    assert (
        chunks[1].choices[0]
        .delta.tool_calls[0].function.name
        == "get_order"
    )

    assert chunks[-1].usage.total_tokens == 120


async def test_streaming_tool_http_success(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "content-type"
    ].startswith(
        "text/event-stream"
    )

    events = parse_events(response)

    assert events[-1] == "[DONE]"


async def test_streaming_tool_reconstruction(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    accumulator = ToolCallAccumulator()

    for event in parse_events(response):

        if not isinstance(event, dict):
            continue

        for choice in event.get("choices", []):

            for fragment in (
                choice["delta"].get("tool_calls") or []
            ):

                accumulator.add(
                    StreamToolCallDelta.model_validate(
                        fragment
                    )
                )

    calls = accumulator.finalize()

    assert len(calls) == 1

    assert calls[0].id == "call_001"

    assert calls[0].function.name == "get_order"

    assert calls[0].function.parsed_arguments() == {
        "order_id": "ORD-1001"
    }


async def test_streaming_tool_finish_reason(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert (
        events[-3]["choices"][0]["finish_reason"]
        == "tool_calls"
    )


async def test_streaming_tool_usage(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert events[-2]["usage"] == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
    }


async def test_streaming_tool_settlement(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 1

    reservation = reservations[0]

    assert reservation["status"] == "settled"

    assert reservation["prompt_tokens"] == 100

    assert reservation["completion_tokens"] == 20

    assert reservation["total_tokens"] == 120


async def test_unknown_streaming_function_rejected(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(
            name="unknown_function"
        ),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert events[-1]["error"]["code"] == (
        "stream_interrupted"
    )

    assert "[DONE]" not in events

    reservations = await get_reservations(
        db_connection,
        response,
    )

    assert len(reservations) == 1

    assert reservations[0]["status"] == (
        "pending_reconciliation"
    )


async def test_incomplete_tool_arguments_rejected(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(
            arguments='"ORD-1001"'
        ),
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    events = parse_events(response)

    assert events[-1]["error"]["code"] == (
        "stream_interrupted"
    )

    assert "[DONE]" not in events


async def test_disabled_tool_calls_rejected(
    authenticated_client,
    monkeypatch,
):

    install_stream(
        monkeypatch,
        make_tool_events(),
    )

    payload = make_payload()

    payload["tool_choice"] = "none"

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    events = parse_events(response)

    assert events[-1]["error"]["code"] == (
        "stream_interrupted"
    )

    assert "[DONE]" not in events


async def test_required_tool_missing(
    authenticated_client,
    monkeypatch,
):

    events = [
        make_chunk({
            "role": "assistant"
        }),

        make_chunk({
            "content": "Ordinary text"
        }),

        make_chunk(
            {},
            finish_reason="stop",
        ),

        {
            "choices": [],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            },
        },
    ]

    install_stream(
        monkeypatch,
        events,
    )

    payload = make_payload()

    payload["tool_choice"] = "required"

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    result = parse_events(response)

    assert result[-1]["error"]["code"] == (
        "stream_interrupted"
    )

    assert "[DONE]" not in result


async def test_streaming_tools_require_authentication(
    eval_client,
):

    response = await eval_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 401