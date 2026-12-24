import json

import pytest

from pydantic import ValidationError

from backend.gateway.tools.accumulator import (
    ToolAssemblyError,
    ToolCallAccumulator,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
    StreamChoice,
    StreamDelta,
    StreamToolCallDelta,
)

from backend.gateway.streaming.sse import (
    encode_sse_chunk,
)


def delta(
    *,
    index=0,
    call_id=None,
    name=None,
    arguments=None,
):

    return StreamToolCallDelta(
        index=index,
        id=call_id,
        function={
            "name": name,
            "arguments": arguments,
        },
    )


def test_empty_accumulator():

    accumulator = ToolCallAccumulator()

    assert not accumulator.has_calls


def test_single_tool_call():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
            arguments='{"order_id":"ORD-1001"}',
        )
    )

    calls = accumulator.finalize()

    assert len(calls) == 1

    assert calls[0].id == "call_001"


def test_fragmented_arguments():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
        )
    )

    accumulator.add(
        delta(arguments='{"order_id":')
    )

    accumulator.add(
        delta(arguments='"ORD-1001"}')
    )

    call = accumulator.finalize()[0]

    assert call.function.parsed_arguments() == {
        "order_id": "ORD-1001"
    }


def test_fragmented_function_name():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_",
        )
    )

    accumulator.add(
        delta(
            name="order",
            arguments="{}",
        )
    )

    call = accumulator.finalize()[0]

    assert call.function.name == "get_order"


def test_parallel_interleaved_calls():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            index=0,
            call_id="call_001",
            name="get_order",
            arguments='{"id":',
        )
    )

    accumulator.add(
        delta(
            index=1,
            call_id="call_002",
            name="get_customer",
            arguments='{"id":',
        )
    )

    accumulator.add(
        delta(
            index=1,
            arguments="2}",
        )
    )

    accumulator.add(
        delta(
            index=0,
            arguments="1}",
        )
    )

    calls = accumulator.finalize()

    assert len(calls) == 2

    assert calls[0].function.parsed_arguments() == {
        "id": 1
    }

    assert calls[1].function.parsed_arguments() == {
        "id": 2
    }


def test_unicode_arguments():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="translate",
            arguments='{"text":"नमस्ते दुनिया"}',
        )
    )

    call = accumulator.finalize()[0]

    assert call.function.parsed_arguments() == {
        "text": "नमस्ते दुनिया"
    }


def test_missing_call_id():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            name="get_order",
            arguments="{}",
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


def test_missing_function_name():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            arguments="{}",
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


def test_changed_call_id():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(call_id="call_001")
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.add(
            delta(call_id="call_002")
        )


def test_duplicate_call_id():

    accumulator = ToolCallAccumulator()

    for index in (0, 1):

        accumulator.add(
            delta(
                index=index,
                call_id="same-id",
                name="get_order",
                arguments="{}",
            )
        )

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


def test_missing_index():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            index=1,
            call_id="call_002",
            name="get_order",
            arguments="{}",
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


@pytest.mark.parametrize(
    "arguments",
    [
        '{"id":',
        "invalid",
        "[]",
        "null",
        '{"amount":NaN}',
        '{"id":1,"id":2}',
    ],
)
def test_invalid_completed_arguments(arguments):

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
            arguments=arguments,
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


def test_empty_finalize_rejected():

    with pytest.raises(ToolAssemblyError):

        ToolCallAccumulator().finalize()


def test_double_finalize_rejected():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
            arguments="{}",
        )
    )

    accumulator.finalize()

    with pytest.raises(ToolAssemblyError):

        accumulator.finalize()


def test_append_after_finalize_rejected():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
            arguments="{}",
        )
    )

    accumulator.finalize()

    with pytest.raises(ToolAssemblyError):

        accumulator.add(
            delta(arguments="{}")
        )


def test_argument_size_limit():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="get_order",
            arguments="a" * 40000,
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.add(
            delta(
                arguments="b" * 30000
            )
        )


def test_function_name_size_limit():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        delta(
            call_id="call_001",
            name="a" * 60,
        )
    )

    with pytest.raises(ToolAssemblyError):

        accumulator.add(
            delta(name="b" * 10)
        )


@pytest.mark.parametrize(
    "index",
    [-1, 128, 999],
)
def test_invalid_tool_indexes(index):

    with pytest.raises(ValidationError):

        StreamToolCallDelta(
            index=index
        )


def test_metadata_preserved():

    accumulator = ToolCallAccumulator()

    accumulator.add(
        StreamToolCallDelta(
            index=0,
            id="call_001",
            type="function",
            function={
                "name": "get_order",
                "arguments": "{}",
            },
            extra_content={
                "google": {
                    "thought_signature": "test-signature"
                }
            },
        )
    )

    call = accumulator.finalize()[0]

    assert call.extra_content == {
        "google": {
            "thought_signature": "test-signature"
        }
    }


def test_sse_tool_call_serialization():

    chunk = ChatCompletionChunk(
        id="chatcmpl-test",
        created=1700000000,
        model="mock-model",
        choices=[
            StreamChoice(
                delta=StreamDelta(
                    tool_calls=[
                        delta(
                            call_id="call_001",
                            name="get_order",
                            arguments='{"id":',
                        )
                    ]
                )
            )
        ],
    )

    encoded = encode_sse_chunk(chunk)

    payload = json.loads(encoded[6:-2])

    call = (
        payload["choices"][0]
        ["delta"]["tool_calls"][0]
    )

    assert call["index"] == 0

    assert call["id"] == "call_001"

    assert call["function"]["name"] == "get_order"

    assert call["function"]["arguments"] == '{"id":'


def test_sse_argument_fragment_excludes_nulls():

    chunk = ChatCompletionChunk(
        id="chatcmpl-test",
        created=1700000000,
        model="mock-model",
        choices=[
            StreamChoice(
                delta=StreamDelta(
                    tool_calls=[
                        delta(
                            arguments='"ORD-1001"}'
                        )
                    ]
                )
            )
        ],
    )

    payload = json.loads(
        encode_sse_chunk(chunk)[6:-2]
    )

    call = (
        payload["choices"][0]
        ["delta"]["tool_calls"][0]
    )

    assert call == {
        "index": 0,
        "function": {
            "arguments": '"ORD-1001"}'
        },
    }