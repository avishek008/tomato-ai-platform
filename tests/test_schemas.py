import pytest

from pydantic import ValidationError

from backend.gateway.schemas import (
    AssistantMessage,
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    TokenUsage,
)


def test_valid_chat_request():
    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello Tomato AI"
            }
        ]
    )

    assert request.model == "auto"
    assert request.temperature == 0.7
    assert request.max_tokens == 512
    assert request.stream is False


def test_invalid_temperature():
    with pytest.raises(ValidationError):
        ChatCompletionRequest(
            model="auto",
            messages=[
                {
                    "role": "user",
                    "content": "Hello"
                }
            ],
            temperature=10
        )


def test_empty_messages():
    with pytest.raises(ValidationError):
        ChatCompletionRequest(
            model="auto",
            messages=[]
        )


def test_invalid_role():
    with pytest.raises(ValidationError):
        ChatCompletionRequest(
            model="auto",
            messages=[
                {
                    "role": "admin",
                    "content": "Hello"
                }
            ]
        )


def test_negative_max_tokens():
    with pytest.raises(ValidationError):
        ChatCompletionRequest(
            model="auto",
            messages=[
                {
                    "role": "user",
                    "content": "Hello"
                }
            ],
            max_tokens=-100
        )


def test_unknown_model_allowed():
    request = ChatCompletionRequest(
        model="unknown-model-123",
        messages=[
            {
                "role": "user",
                "content": "Hello"
            }
        ]
    )

    assert request.model == "unknown-model-123"


def test_valid_token_usage():
    usage = TokenUsage(
        prompt_tokens=10,
        completion_tokens=8,
        total_tokens=18
    )

    assert usage.total_tokens == 18


def test_invalid_token_usage():
    with pytest.raises(ValidationError):
        TokenUsage(
            prompt_tokens=10,
            completion_tokens=8,
            total_tokens=100
        )


def test_valid_chat_response():
    response = ChatCompletionResponse(
        id="chatcmpl-test123",
        created=1797955200,
        model="mock-model",
        choices=[
            ChatChoice(
                index=0,
                message=AssistantMessage(
                    content="Hello from Tomato AI"
                ),
                finish_reason="stop"
            )
        ],
        usage=TokenUsage(
            prompt_tokens=10,
            completion_tokens=8,
            total_tokens=18
        )
    )

    assert response.object == "chat.completion"
    assert response.model == "mock-model"
    assert response.choices[0].message.role == "assistant"
    assert response.choices[0].message.content == "Hello from Tomato AI"
    assert response.usage.total_tokens == 18