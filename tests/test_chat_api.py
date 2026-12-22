from fastapi.testclient import TestClient

from backend.gateway.main import app


client = TestClient(app)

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


def test_chat_completion_success():
    response = client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["object"] == "chat.completion"
    assert data["model"] == "mock-model"
    assert data["id"].startswith("chatcmpl-")


def test_chat_completion_content():
    response = client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    data = response.json()

    message = data["choices"][0]["message"]

    assert message["role"] == "assistant"
    assert message["content"] == "Mock response: Hello Tomato AI"


def test_chat_completion_usage():
    response = client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    usage = response.json()["usage"]

    assert usage["prompt_tokens"] == 3
    assert usage["completion_tokens"] == 5
    assert usage["total_tokens"] == 8


def test_empty_messages_rejected():
    payload = create_payload()
    payload["messages"] = []

    response = client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 422


def test_invalid_temperature_rejected():
    payload = create_payload()
    payload["temperature"] = 100

    response = client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 422


def test_unknown_model_accepted():
    payload = create_payload()
    payload["model"] = "unknown-model-123"

    response = client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 200


def test_streaming_not_implemented():
    payload = create_payload()
    payload["stream"] = True

    response = client.post(
        CHAT_ENDPOINT,
        json=payload,
    )

    assert response.status_code == 501


def test_chat_get_method_rejected():
    response = client.get(CHAT_ENDPOINT)

    assert response.status_code == 405