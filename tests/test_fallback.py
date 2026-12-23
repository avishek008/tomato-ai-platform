from unittest.mock import AsyncMock

import httpx
import pytest

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.shared.config import get_settings


pytestmark = pytest.mark.anyio


CHAT_ENDPOINT = "/v1/chat/completions"


def create_payload():

    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Testing provider fallback",
            }
        ],
    }


async def test_normal_provider_selection(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-primary"

    assert response.headers[
        "X-Tomato-Fallback"
    ] == "false"


async def test_chaos_provider_fallback(
    authenticated_client,
    monkeypatch,
):

    monkeypatch.setattr(
        get_settings(),
        "eval_enabled",
        True,
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
        headers={
            "X-Tomato-Chaos": "fail-provider=mock-primary"
        },
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-secondary"

    assert response.headers[
        "X-Tomato-Fallback"
    ] == "true"

    assert response.json()["model"] == "mock-backup-model"


async def test_chaos_request_isolation(
    authenticated_client,
    monkeypatch,
):

    monkeypatch.setattr(
        get_settings(),
        "eval_enabled",
        True,
    )

    first_response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
        headers={
            "X-Tomato-Chaos": "fail-provider=mock-primary"
        },
    )

    second_response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert first_response.headers[
        "X-Tomato-Provider"
    ] == "mock-secondary"

    assert second_response.headers[
        "X-Tomato-Provider"
    ] == "mock-primary"


async def test_chaos_disabled(
    authenticated_client,
    monkeypatch,
):

    monkeypatch.setattr(
        get_settings(),
        "eval_enabled",
        False,
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
        headers={
            "X-Tomato-Chaos": "fail-provider=mock-primary"
        },
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-primary"


async def test_provider_timeout(
    authenticated_client,
    monkeypatch,
):

    primary = provider_registry.get("mock-primary")

    monkeypatch.setattr(
        primary,
        "chat_completion",
        AsyncMock(side_effect=TimeoutError()),
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-secondary"


@pytest.mark.parametrize("status_code", [429, 500, 503])
async def test_provider_http_failure(
    authenticated_client,
    monkeypatch,
    status_code,
):

    primary = provider_registry.get("mock-primary")

    request = httpx.Request(
        "POST",
        "https://mock-provider.example/chat",
    )

    provider_response = httpx.Response(
        status_code,
        request=request,
    )

    error = httpx.HTTPStatusError(
        "Simulated provider failure",
        request=request,
        response=provider_response,
    )

    monkeypatch.setattr(
        primary,
        "chat_completion",
        AsyncMock(side_effect=error),
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200

    assert response.headers[
        "X-Tomato-Provider"
    ] == "mock-secondary"

    assert response.headers[
        "X-Tomato-Fallback"
    ] == "true"


async def test_all_providers_unavailable(
    authenticated_client,
    monkeypatch,
):

    for provider_name in provider_registry.list_providers():

        provider = provider_registry.get(provider_name)

        monkeypatch.setattr(
            provider,
            "chat_completion",
            AsyncMock(side_effect=TimeoutError()),
        )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 503

    assert response.json()["detail"] == (
        "All LLM providers are unavailable"
    )