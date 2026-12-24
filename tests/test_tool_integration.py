import json

from uuid import UUID

import httpx
import pytest

from pydantic import SecretStr, ValidationError

from sqlalchemy import select

from backend.gateway.budgets.execution import (
    RequestBudget,
)

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.registry import (
    provider_registry,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
)

from backend.gateway.schemas import (
    AssistantMessage,
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
)

from backend.shared.models import BudgetReservation


CHAT_URL = "/v1/chat/completions"


ORDER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_order",
        "description": "Retrieve an order by ID",
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string"
                }
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
}


TOOL_CALL = {
    "id": "call_order_001",
    "type": "function",
    "function": {
        "name": "get_order",
        "arguments": '{"order_id":"ORD-1001"}',
    },
}


def make_payload():

    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Check order ORD-1001",
            }
        ],
        "tools": [ORDER_TOOL],
        "tool_choice": "auto",
        "max_tokens": 512,
        "stream": False,
    }


def make_followup():

    payload = make_payload()

    payload["messages"].extend([
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [TOOL_CALL],
        },
        {
            "role": "tool",
            "tool_call_id": "call_order_001",
            "content": json.dumps({
                "order_id": "ORD-1001",
                "status": "delivered",
                "amount_inr": 1299,
            }),
        },
    ])

    return payload


def make_tool_response():

    return {
        "id": "chatcmpl-tool-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "mock-model",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [TOOL_CALL],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
        },
    }


def test_tool_request_accepted():

    request = ChatCompletionRequest.model_validate(
        make_payload()
    )

    assert request.has_tool_context()

    assert request.tools[0].function.name == (
        "get_order"
    )


def test_tool_history_accepted():

    request = ChatCompletionRequest.model_validate(
        make_followup()
    )

    assert len(request.messages) == 3

    assert request.messages[-1].role == "tool"


def test_assistant_null_content_with_tools():

    message = AssistantMessage(
        content=None,
        tool_calls=[TOOL_CALL],
    )

    assert message.content is None

    assert len(message.tool_calls) == 1


def test_assistant_without_content_or_tools():

    with pytest.raises(ValidationError):

        AssistantMessage(
            content=None
        )


def test_user_tool_calls_rejected():

    with pytest.raises(ValidationError):

        ChatMessage(
            role="user",
            content="Hello",
            tool_calls=[TOOL_CALL],
        )


def test_tool_result_without_id_rejected():

    with pytest.raises(ValidationError):

        ChatMessage(
            role="tool",
            content="Result",
        )


def test_orphan_tool_result_rejected():

    payload = make_payload()

    payload["messages"].append({
        "role": "tool",
        "tool_call_id": "unknown",
        "content": "Result",
    })

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_missing_tool_result_rejected():

    payload = make_followup()

    payload["messages"].pop()

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_wrong_tool_call_id_rejected():

    payload = make_followup()

    payload["messages"][-1]["tool_call_id"] = (
        "wrong-id"
    )

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_duplicate_tool_result_rejected():

    payload = make_followup()

    payload["messages"].append(
        payload["messages"][-1].copy()
    )

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_duplicate_tool_call_rejected():

    payload = make_followup()

    payload["messages"][1]["tool_calls"] = [
        TOOL_CALL,
        TOOL_CALL,
    ]

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_interrupted_tool_history_rejected():

    payload = make_followup()

    payload["messages"].insert(
        2,
        {
            "role": "user",
            "content": "Another question",
        },
    )

    with pytest.raises(ValidationError):

        ChatCompletionRequest.model_validate(
            payload
        )


def test_tool_response_parsing():

    response = ChatCompletionResponse.model_validate(
        make_tool_response()
    )

    choice = response.choices[0]

    assert choice.finish_reason == "tool_calls"

    assert (
        choice.message.tool_calls[0].function.name
        == "get_order"
    )


def test_tool_arguments_parsing():

    response = ChatCompletionResponse.model_validate(
        make_tool_response()
    )

    function = (
        response.choices[0]
        .message.tool_calls[0]
        .function
    )

    assert function.parsed_arguments() == {
        "order_id": "ORD-1001"
    }


def test_invalid_finish_reason_rejected():

    with pytest.raises(ValidationError):

        ChatChoice(
            message={
                "role": "assistant",
                "content": "Hello",
            },
            finish_reason="tool_calls",
        )


def test_provider_metadata_preserved():

    payload = make_tool_response()

    call = {
        **TOOL_CALL,
        "extra_content": {
            "google": {
                "thought_signature": "test-signature"
            }
        },
    }

    payload["choices"][0]["message"]["tool_calls"] = [
        call
    ]

    response = ChatCompletionResponse.model_validate(
        payload
    )

    result = response.model_dump(
        exclude_none=True
    )

    returned_call = (
        result["choices"][0]
        ["message"]["tool_calls"][0]
    )

    assert returned_call["extra_content"] == (
        call["extra_content"]
    )


def test_tool_budget_includes_definitions():

    tool_request = (
        ChatCompletionRequest.model_validate(
            make_payload()
        )
    )

    text_request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Check order ORD-1001",
            }
        ],
    )

    provider = PROVIDER_METADATA["mock-primary"]

    tool_estimate = RequestBudget.estimate_input_tokens(
        tool_request,
        provider,
    )

    text_estimate = RequestBudget.estimate_input_tokens(
        text_request,
        provider,
    )

    assert tool_estimate > text_estimate


def test_tool_history_increases_budget():

    initial = ChatCompletionRequest.model_validate(
        make_payload()
    )

    followup = ChatCompletionRequest.model_validate(
        make_followup()
    )

    provider = PROVIDER_METADATA["mock-primary"]

    assert RequestBudget.estimate_input_tokens(
        followup,
        provider,
    ) > RequestBudget.estimate_input_tokens(
        initial,
        provider,
    )


def test_regular_text_estimation_unchanged():

    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Testing Tomato AI Gateway",
            }
        ],
    )

    assert request.routing_input_tokens() == 4

    assert not request.has_tool_context()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "provider_class",
    [GroqProvider, GeminiProvider],
)
async def test_provider_tool_payload(provider_class):

    async with httpx.AsyncClient() as client:

        provider = provider_class(
            client=client,
            api_key=SecretStr("test-key"),
        )

        request = ChatCompletionRequest.model_validate(
            make_payload()
        )

        payload = provider.build_payload(request)

        assert payload["tools"] == [ORDER_TOOL]

        assert payload["tool_choice"] == "auto"

        assert payload["stream"] is False

        assert payload["model"] == provider.model_name


@pytest.mark.anyio
@pytest.mark.parametrize(
    "provider_class",
    [GroqProvider, GeminiProvider],
)
async def test_provider_tool_response(provider_class):

    def handler(request):

        payload = json.loads(request.content)

        assert payload["tools"][0]["function"]["name"] == (
            "get_order"
        )

        return httpx.Response(
            200,
            json=make_tool_response(),
            request=request,
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:

        provider = provider_class(
            client=client,
            api_key=SecretStr("test-key"),
        )

        request = ChatCompletionRequest.model_validate(
            make_payload()
        )

        response = await provider.chat_completion(
            request
        )

        assert (
            response.choices[0].finish_reason
            == "tool_calls"
        )

        assert response.usage.total_tokens == 120


@pytest.mark.anyio
async def test_named_tool_selection_payload():

    payload = make_payload()

    payload["tool_choice"] = {
        "type": "function",
        "function": {
            "name": "get_order"
        },
    }

    request = ChatCompletionRequest.model_validate(
        payload
    )

    async with httpx.AsyncClient() as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        result = provider.build_payload(request)

        assert result["tool_choice"] == (
            payload["tool_choice"]
        )


@pytest.mark.anyio
async def test_regular_payload_excludes_tools():

    request = ChatCompletionRequest(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Hello",
            }
        ],
    )

    async with httpx.AsyncClient() as client:

        provider = GroqProvider(
            client=client,
            api_key=SecretStr("test-key"),
        )

        payload = provider.build_payload(request)

        assert "tools" not in payload

        assert "tool_choice" not in payload

        assert "parallel_tool_calls" not in payload


@pytest.mark.anyio
async def test_gateway_tool_call_response(
    authenticated_client,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    async def generate_call(request):

        assert request.tools is not None

        return ChatCompletionResponse.model_validate(
            make_tool_response()
        )

    monkeypatch.setattr(
        primary,
        "chat_completion",
        generate_call,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    result = response.json()

    choice = result["choices"][0]

    assert choice["finish_reason"] == "tool_calls"

    assert (
        choice["message"]["tool_calls"][0]
        ["function"]["name"]
        == "get_order"
    )


@pytest.mark.anyio
async def test_gateway_tool_call_accounting(
    authenticated_client,
    db_connection,
    monkeypatch,
):

    primary = provider_registry.get(
        "mock-primary"
    )

    async def generate_call(request):

        return ChatCompletionResponse.model_validate(
            make_tool_response()
        )

    monkeypatch.setattr(
        primary,
        "chat_completion",
        generate_call,
    )

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 200

    request_id = UUID(
        response.headers["X-Tomato-Request-ID"]
    )

    statement = select(
        BudgetReservation.__table__
    ).where(
        BudgetReservation.request_id
        == request_id
    )

    result = await db_connection.execute(
        statement
    )

    reservation = result.mappings().one()

    assert reservation["status"] == "settled"

    assert reservation["prompt_tokens"] == 100

    assert reservation["completion_tokens"] == 20

    assert reservation["total_tokens"] == 120


@pytest.mark.anyio
async def test_gateway_tool_followup(
    authenticated_client,
):

    response = await authenticated_client.post(
        CHAT_URL,
        json=make_followup(),
    )

    assert response.status_code == 200

    assert (
        response.json()["choices"][0]["message"]["role"]
        == "assistant"
    )


@pytest.mark.anyio
async def test_gateway_invalid_tool_history(
    authenticated_client,
):

    payload = make_followup()

    payload["messages"].pop()

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_streaming_tools_accepted(
    authenticated_client,
):

    payload = make_payload()

    payload["stream"] = True

    response = await authenticated_client.post(
        CHAT_URL,
        json=payload,
    )

    assert response.status_code == 200

    assert response.headers[
        "content-type"
    ].startswith(
        "text/event-stream"
    )

    assert response.text.endswith(
        "data: [DONE]\n\n"
    )


@pytest.mark.anyio
async def test_tool_call_authentication_required(
    eval_client,
):

    response = await eval_client.post(
        CHAT_URL,
        json=make_payload(),
    )

    assert response.status_code == 401