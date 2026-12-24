import pytest

from backend.gateway.providers.mock_provider import (
    MockProvider,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)


pytestmark = pytest.mark.anyio


@pytest.fixture
def provider():

    return MockProvider(
        stream_delay=0
    )


def make_request(
    content="Testing Tomato AI Gateway",
    max_tokens=100,
):

    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": content,
            }
        ],
        max_tokens=max_tokens,
        stream=True,
    )


async def collect_chunks(
    provider,
    request,
):

    return [
        chunk
        async for chunk in (
            provider.stream_chat_completion(
                request
            )
        )
    ]


def extract_content(chunks):

    return "".join(
        choice.delta.content or ""
        for chunk in chunks
        for choice in chunk.choices
    )


async def test_stream_returns_chunks(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert len(chunks) > 3

    assert all(
        isinstance(chunk, ChatCompletionChunk)
        for chunk in chunks
    )


async def test_initial_assistant_role(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert (
        chunks[0].choices[0].delta.role
        == "assistant"
    )


async def test_stream_content(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert extract_content(chunks) == (
        "Mock response: Testing Tomato AI Gateway"
    )


async def test_consistent_completion_id(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert len({
        chunk.id for chunk in chunks
    }) == 1


async def test_consistent_timestamp(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert len({
        chunk.created for chunk in chunks
    }) == 1


async def test_consistent_model(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert all(
        chunk.model == "mock-model"
        for chunk in chunks
    )


async def test_finish_reason_stop(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert (
        chunks[-2].choices[0].finish_reason
        == "stop"
    )


async def test_finish_reason_length(provider):

    chunks = await collect_chunks(
        provider,
        make_request(max_tokens=2),
    )

    assert (
        chunks[-2].choices[0].finish_reason
        == "length"
    )

    assert extract_content(chunks) == (
        "Mock response:"
    )


async def test_final_usage(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    usage = chunks[-1].usage

    assert usage is not None

    assert usage.prompt_tokens == 4

    assert usage.completion_tokens == 6

    assert usage.total_tokens == 10

    assert chunks[-1].choices == []


async def test_usage_emitted_once(provider):

    chunks = await collect_chunks(
        provider,
        make_request(),
    )

    assert sum(
        chunk.usage is not None
        for chunk in chunks
    ) == 1


async def test_stream_matches_normal_completion(
    provider,
):

    request = make_request()

    normal = await provider.chat_completion(
        request.model_copy(
            update={"stream": False}
        )
    )

    chunks = await collect_chunks(
        provider,
        request,
    )

    assert extract_content(chunks) == (
        normal.choices[0].message.content
    )

    assert chunks[-1].usage == normal.usage


async def test_unicode_streaming(provider):

    content = "नमस्ते दुनिया 🍅"

    chunks = await collect_chunks(
        provider,
        make_request(content),
    )

    assert extract_content(chunks) == (
        f"Mock response: {content}"
    )


async def test_whitespace_preserved(provider):

    content = "Hello   Tomato\nAI\tGateway  "

    chunks = await collect_chunks(
        provider,
        make_request(content),
    )

    assert extract_content(chunks) == (
        f"Mock response: {content}"
    )


async def test_stream_can_close_early(provider):

    stream = provider.stream_chat_completion(
        make_request()
    )

    first = await anext(stream)

    assert first.choices[0].delta.role == (
        "assistant"
    )

    await stream.aclose()

    with pytest.raises(StopAsyncIteration):

        await anext(stream)


async def test_unique_completion_ids(provider):

    first = await collect_chunks(
        provider,
        make_request(),
    )

    second = await collect_chunks(
        provider,
        make_request(),
    )

    assert first[0].id != second[0].id


async def test_negative_delay_rejected():

    with pytest.raises(ValueError):

        MockProvider(stream_delay=-1)