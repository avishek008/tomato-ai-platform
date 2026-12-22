import asyncio

from backend.gateway.providers.mock_provider import MockProvider

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


def create_request():
    return ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello Tomato AI"
            }
        ]
    )


def test_mock_provider_response():

    provider = MockProvider()

    request = create_request()

    response = asyncio.run(
        provider.chat_completion(request)
    )

    assert isinstance(response, ChatCompletionResponse)

    assert response.object == "chat.completion"

    assert response.model == "mock-model"


def test_mock_provider_message():

    provider = MockProvider()

    request = create_request()

    response = asyncio.run(
        provider.chat_completion(request)
    )

    assert response.choices[0].message.role == "assistant"

    assert response.choices[0].message.content == (
        "Mock response: Hello Tomato AI"
    )


def test_mock_provider_token_usage():

    provider = MockProvider()

    request = create_request()

    response = asyncio.run(
        provider.chat_completion(request)
    )

    assert response.usage.prompt_tokens == 3

    assert response.usage.completion_tokens == 5

    assert response.usage.total_tokens == 8


def test_mock_provider_unique_ids():

    provider = MockProvider()

    request = create_request()

    response_one = asyncio.run(
        provider.chat_completion(request)
    )

    response_two = asyncio.run(
        provider.chat_completion(request)
    )

    assert response_one.id != response_two.id

    assert response_one.id.startswith("chatcmpl-")