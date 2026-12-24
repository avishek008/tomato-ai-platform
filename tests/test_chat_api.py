import pytest


pytestmark = pytest.mark.anyio


CHAT_ENDPOINT = "/v1/chat/completions"


def create_payload():
    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Hello Tomato AI",
            }
        ],
    }


async def test_chat_completion_success(
    authenticated_client,
):
    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["object"] == "chat.completion"
    assert data["model"] == "mock-model"
    assert data["id"].startswith("chatcmpl-")


async def test_chat_completion_content(
    authenticated_client,
):
    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    data = response.json()
    message = data["choices"][0]["message"]

    assert message["role"] == "assistant"
    assert message["content"] == "Mock response: Hello Tomato AI"


async def test_chat_completion_usage(
    authenticated_client,
):
    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    usage = response.json()["usage"]

    assert usage["prompt_tokens"] == 3
    assert usage["completion_tokens"] == 5
    assert usage["total_tokens"] == 8


async def test_empty_messages_rejected(
    authenticated_client,
):
    payload = create_payload()
    payload["messages"] = []

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 422


async def test_invalid_temperature_rejected(
    authenticated_client,
):
    payload = create_payload()
    payload["temperature"] = 100

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 422


async def test_unknown_model_accepted(
    authenticated_client,
):
    payload = create_payload()
    payload["model"] = "unknown-model-123"

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 200


async def test_streaming_completion_success(
    authenticated_client,
):

    payload = create_payload()

    payload["stream"] = True

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 200

    assert response.headers[
        "content-type"
    ].startswith(
        "text/event-stream"
    )

    assert response.text.startswith(
        "data: "
    )

    assert response.text.endswith(
        "data: [DONE]\n\n"
    )


async def test_chat_get_method_rejected(
    authenticated_client,
):
    response = await authenticated_client.get(
        CHAT_ENDPOINT
    )

    assert response.status_code == 405