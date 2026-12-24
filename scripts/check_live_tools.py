import argparse
import asyncio
import json

from contextlib import suppress

import httpx

from backend.gateway.tools.schemas import ToolCall

from backend.shared.database import engine

from scripts.check_live_gateway import (
    BASE_URL,
    CHAT_URL,
    check_gateway,
    create_team,
    verify_accounting,
)


ORDER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_order",
        "description": (
            "Retrieve the current order status and amount "
            "for a specified customer order ID."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": (
                        "Order identifier such as ORD-1001"
                    ),
                }
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
}


MOCK_ORDERS = {
    "ORD-1001": {
        "order_id": "ORD-1001",
        "status": "delivered",
        "amount_inr": 1299,
        "refund_eligible": True,
    }
}


def heading(title):

    print()
    print("=" * 65)
    print(title)
    print("=" * 65)


def execute_order_lookup(call):

    if call.function.name != "get_order":

        raise RuntimeError(
            "Unexpected function requested"
        )

    arguments = call.function.parsed_arguments()

    if set(arguments) != {"order_id"}:

        raise RuntimeError(
            "Unexpected tool arguments"
        )

    order_id = arguments["order_id"]

    if not isinstance(order_id, str):

        raise RuntimeError(
            "Order ID must be a string"
        )

    if order_id != "ORD-1001":

        raise RuntimeError(
            "Order is outside the authorized test scope"
        )

    return MOCK_ORDERS[order_id].copy()


async def send_completion(
    client,
    headers,
    payload,
    expected_provider,
):

    response = await client.post(
        CHAT_URL,
        headers=headers,
        json=payload,
    )

    print("HTTP status:", response.status_code)

    if response.status_code != 200:

        with suppress(ValueError, AttributeError):

            detail = response.json().get("detail")

            if isinstance(detail, dict):

                print(
                    "Error code:",
                    detail.get("code"),
                )

        raise RuntimeError(
            f"Gateway returned HTTP {response.status_code}"
        )

    provider = response.headers[
        "X-Tomato-Provider"
    ]

    request_id = response.headers[
        "X-Tomato-Request-ID"
    ]

    print("Provider:", provider)

    print("Request ID:", request_id)

    print(
        "Fallback:",
        response.headers["X-Tomato-Fallback"],
    )

    if provider != expected_provider:

        raise RuntimeError(
            f"Expected {expected_provider}, got {provider}"
        )

    body = response.json()

    usage = body["usage"]

    print("Prompt tokens:", usage["prompt_tokens"])

    print(
        "Completion tokens:",
        usage["completion_tokens"],
    )

    print("Total tokens:", usage["total_tokens"])

    await verify_accounting(
        request_id,
        provider,
        usage,
    )

    return body


async def verify_provider(
    client,
    headers,
    *,
    provider,
    model,
):

    heading(f"{provider.upper()} TOOL CALLING")

    messages = [
        {
            "role": "system",
            "content": (
                "You are an order support assistant. "
                "Always retrieve order information using "
                "the provided get_order function. "
                "Never invent order information. "
                "After receiving the tool result, report "
                "the order ID, status and amount."
            ),
        },
        {
            "role": "user",
            "content": (
                "Please check order ORD-1001. "
                "Tell me its status and amount."
            ),
        },
    ]

    # Keep both turns on the same provider.
    # This also avoids passing provider-specific
    # conversation metadata to another provider.

    request_headers = dict(headers)

    other_provider = (
        "gemini"
        if provider == "groq"
        else "groq"
    )

    request_headers["X-Tomato-Chaos"] = (
        f"fail-provider={other_provider}"
    )

    initial_payload = {
        "model": model,
        "messages": messages,
        "tools": [ORDER_TOOL],
        "tool_choice": "auto",
        "temperature": 0.2,
        "max_tokens": 1024,
        "stream": False,
    }

    print("\nSTEP 1 — Request function call\n")

    first = await send_completion(
        client,
        request_headers,
        initial_payload,
        provider,
    )

    choice = first["choices"][0]

    assistant = choice["message"]

    calls = assistant.get("tool_calls") or []

    print(
        "Finish reason:",
        choice["finish_reason"],
    )

    print("Tool calls received:", len(calls))

    if choice["finish_reason"] != "tool_calls":

        raise RuntimeError(
            "Provider did not finish with a tool call"
        )

    if len(calls) != 1:

        raise RuntimeError(
            "Expected exactly one tool call"
        )

    call = ToolCall.model_validate(
        calls[0]
    )

    print("Tool name:", call.function.name)

    print("Tool call ID:", call.id)

    print(
        "Arguments:",
        call.function.parsed_arguments(),
    )

    print("\nSTEP 2 — Execute authorized mock lookup\n")

    result = execute_order_lookup(call)

    print(
        json.dumps(
            result,
            indent=2,
        )
    )

    messages.append(assistant)

    messages.append({
        "role": "tool",
        "tool_call_id": call.id,
        "content": json.dumps(
            result,
            separators=(",", ":"),
        ),
    })

    followup_payload = {
        "model": model,
        "messages": messages,
        "tools": [ORDER_TOOL],
        "tool_choice": "none",
        "temperature": 0.2,
        "max_tokens": 1024,
        "stream": False,
    }

    print("\nSTEP 3 — Generate final answer\n")

    second = await send_completion(
        client,
        request_headers,
        followup_payload,
        provider,
    )

    final_choice = second["choices"][0]

    final_message = final_choice["message"]

    content = final_message.get("content") or ""

    print("\nFINAL ANSWER\n")

    print(content)

    if final_message.get("tool_calls"):

        raise RuntimeError(
            "Unexpected additional tool call"
        )

    if final_choice["finish_reason"] != "stop":

        raise RuntimeError(
            "Final response did not complete normally"
        )

    if not content.strip():

        raise RuntimeError(
            "Missing final response"
        )

    normalized = content.lower().replace(
        ",",
        "",
    )

    if "delivered" not in normalized:

        raise RuntimeError(
            "Order status missing from answer"
        )

    if "1299" not in normalized:

        raise RuntimeError(
            "Order amount missing from answer"
        )

    if "ord-1001" not in normalized:

        raise RuntimeError(
            "Order ID missing from answer"
        )

    print("\nRESULT: PASS")


async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--run-live",
        action="store_true",
    )

    parser.add_argument(
        "--provider",
        choices=["groq", "gemini", "both"],
        default="both",
    )

    args = parser.parse_args()

    try:

        async with httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=60,
            trust_env=False,
        ) as client:

            await check_gateway(client)

            if not args.run_live:

                print(
                    "\nUse --run-live to enable inference."
                )

                return

            headers = await create_team(
                client,
                budget_inr=5,
            )

            providers = {
                "groq": "openai/gpt-oss-20b",
                "gemini": "gemini-3.1-flash-lite",
            }

            results = {}

            for provider, model in providers.items():

                if args.provider not in (
                    "both",
                    provider,
                ):
                    continue

                try:

                    await verify_provider(
                        client,
                        headers,
                        provider=provider,
                        model=model,
                    )

                    results[provider] = "PASS"

                except (
                    RuntimeError,
                    ValueError,
                    httpx.HTTPError,
                ) as exc:

                    if isinstance(exc, RuntimeError):

                        print(
                            "\nVerification failed:",
                            exc,
                        )

                    else:

                        print(
                            "\nVerification failed:",
                            type(exc).__name__,
                        )

                    results[provider] = "FAIL"

            heading("TOOL CALLING SUMMARY")

            for provider, status in results.items():

                print(
                    provider.upper(),
                    status,
                )

            if "FAIL" in results.values():

                raise SystemExit(1)

    finally:

        await engine.dispose()


if __name__ == "__main__":

    asyncio.run(main())