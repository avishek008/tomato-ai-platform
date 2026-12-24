"""Run with PROVIDER_MODE=mock."""
import json
import pytest

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("stream", [False, True])
async def test_redacted_mock_echo(authenticated_client, stream):
    response = await authenticated_client.post("/v1/chat/completions", json={
        "model": "auto", "stream": stream,
        "messages": [{"role": "user", "content": "Email demo@example.org or call +91 98765 43210"}],
    })
    assert response.status_code == 200
    assert "demo@example.org" not in response.text
    assert "98765" not in response.text
    if stream:
        data = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
        assert data[-1] == "[DONE]"
        answer = "".join(choice["delta"].get("content") or ""
                         for item in data[:-1] for choice in json.loads(item)["choices"])
    else:
        answer = response.json()["choices"][0]["message"]["content"]
    assert "[REDACTED_EMAIL]" in answer
    assert "[REDACTED_PHONE]" in answer


async def test_sensitive_json_key_does_not_reach_mock(authenticated_client):
    response = await authenticated_client.post("/v1/chat/completions", json={
        "model": "auto", "messages": [{"role":"user","content":'{"a@example.org":1}'}],
    })
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "redaction_failed"
    assert "a@example.org" not in response.text
