import argparse
import asyncio
import json

import httpx

from backend.gateway.streaming.schemas import (
    StreamToolCallDelta,
)

from backend.gateway.tools.accumulator import (
    ToolCallAccumulator,
)

from backend.shared.database import engine

from scripts.check_live_gateway import (
    BASE_URL,
    CHAT_URL,
    check_gateway,
    create_team,
    verify_accounting,
)

from scripts.check_live_tools import (
    ORDER_TOOL,
    execute_order_lookup,
)


async def check_stream(
    client,
    headers,
    *,
    provider,
    model,
):

    print()
    print("=" * 65)
    print("STREAMING TOOL CALL:", provider.upper())
    print("=" * 65)

    request_headers = dict(headers)

    other = (
        "gemini"
        if provider == "groq"
        else "groq"
    )

    request_headers["X-Tomato-Chaos"] = (
        f"fail-provider={other}"
    )

    messages = [
        {
            "role": "system",
            "content": (
                "You are an order support assistant. "
                "Use the get_order function to retrieve "
                "the customer's order details."
            ),
        },
        {
            "role": "user",
            "content": (
                "Use get_order to check order ORD-1001."
            ),
        },
    ]

    payload = {
        "model": model,
        "messages": messages,
        "tools": [ORDER_TOOL],
        "tool_choice": "auto",
        "max_tokens": 1024,
        "temperature": 0.2,
        "stream": True,
    }

    accumulator = ToolCallAccumulator()

    usage = None

    finish_reason = None

    done = False

    fragment_count = 0

    assistant_metadata = None

    text_fragments = []

    async with client.stream(
        "POST",
        CHAT_URL,
        headers=request_headers,
        json=payload,
    ) as response:

        print("HTTP status:", response.status_code)

        print(
            "Gateway request ID:",
            response.headers.get(
                "X-Tomato-Request-ID"
            ),
        )

        if response.status_code != 200:

            await response.aread()

            try:

                error_body = response.json()

                detail = error_body.get("detail")

                if isinstance(detail, dict):

                    print(
                        "Gateway error code:",
                        detail.get("code"),
                    )

                elif detail in (
                    "All LLM providers are unavailable",
                    "The provider rejected the request",
                    "Upstream provider request failed",
                ):

                    print("Gateway error:", detail)

            except (ValueError, AttributeError):

                print(
                    "No structured gateway error available"
                )

            raise RuntimeError(
                f"HTTP {response.status_code}"
            )

        request_id = response.headers[
            "X-Tomato-Request-ID"
        ]

        selected = response.headers[
            "X-Tomato-Provider"
        ]

        print("Provider:", selected)

        print("Request ID:", request_id)

        if selected != provider:

            raise RuntimeError(
                "Unexpected provider"
            )

        async for line in response.aiter_lines():

            if not line.startswith("data: "):
                continue

            data = line[6:]

            if data == "[DONE]":

                done = True

                break

            event = json.loads(data)

            if "error" in event:

                raise RuntimeError(
                    event["error"].get(
                        "code",
                        "stream_error",
                    )
                )

            if event.get("usage") is not None:

                if usage is not None:

                    raise RuntimeError(
                        "Duplicate usage event"
                    )

                usage = event["usage"]

            for choice in event.get("choices", []):

                delta = choice.get("delta", {})

                if delta.get("content"):

                    text_fragments.append(
                        delta["content"]
                    )

                if delta.get("extra_content") is not None:

                    assistant_metadata = (
                        delta["extra_content"]
                    )

                for fragment in (
                    delta.get("tool_calls") or []
                ):

                    accumulator.add(
                        StreamToolCallDelta.model_validate(
                            fragment
                        )
                    )

                    fragment_count += 1

                    print(
                        "Tool fragment:",
                        fragment_count,
                    )

                if choice.get("finish_reason"):

                    finish_reason = choice[
                        "finish_reason"
                    ]

    if not done:

        raise RuntimeError(
            "Missing DONE marker"
        )

    if finish_reason != "tool_calls":

        raise RuntimeError(
            f"Unexpected finish reason: {finish_reason}"
        )

    if usage is None:

        raise RuntimeError(
            "Missing token usage"
        )

    calls = accumulator.finalize()

    if len(calls) != 1:

        raise RuntimeError(
            "Expected exactly one tool call"
        )

    call = calls[0]

    print("Tool name:", call.function.name)

    print(
        "Arguments:",
        call.function.parsed_arguments(),
    )

    print("Finish reason:", finish_reason)

    print("Usage:", usage)

    await verify_accounting(
        request_id,
        selected,
        usage,
    )

    result = execute_order_lookup(call)

    print("Mock order lookup successful")

    assistant = {
        "role": "assistant",
        "tool_calls": [
            call.model_dump(
                mode="json",
                exclude_none=True,
            )
        ],
    }

    if text_fragments:

        assistant["content"] = "".join(
            text_fragments
        )

    if assistant_metadata is not None:

        assistant["extra_content"] = (
            assistant_metadata
        )

    messages.append(assistant)

    messages.append({
        "role": "tool",
        "tool_call_id": call.id,
        "content": json.dumps(result),
    })

    followup = {
        "model": model,
        "messages": messages,
        "tools": [ORDER_TOOL],
        "tool_choice": "none",
        "max_tokens": 1024,
        "temperature": 0.2,
        "stream": False,
    }

    response = await client.post(
        CHAT_URL,
        headers=request_headers,
        json=followup,
    )

    if response.status_code != 200:

        raise RuntimeError(
            f"Follow-up HTTP {response.status_code}"
        )

    body = response.json()

    choice = body["choices"][0]

    content = choice["message"].get(
        "content"
    ) or ""

    if (
        choice["finish_reason"] != "stop"
        or not content.strip()
        or choice["message"].get("tool_calls")
    ):

        raise RuntimeError(
            "Invalid final answer"
        )

    if (
        response.headers["X-Tomato-Provider"]
        != provider
    ):

        raise RuntimeError(
            "Follow-up provider mismatch"
        )

    await verify_accounting(
        response.headers["X-Tomato-Request-ID"],
        provider,
        body["usage"],
    )

    print("\nFINAL ANSWER\n")

    print(content)

    normalized = content.lower().replace(",", "")

    if (
        "delivered" not in normalized
        or "1299" not in normalized
    ):

        raise RuntimeError(
            "Final answer missing order information"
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
                    "Use --run-live to enable inference."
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

                    await check_stream(
                        client,
                        headers,
                        provider=provider,
                        model=model,
                    )

                    results[provider] = "PASS"

                except RuntimeError as exc:

                    print("Verification failed:", exc)

                    results[provider] = "FAIL"

                except (
                    ValueError,
                    httpx.HTTPError,
                ) as exc:

                    print(
                        "Verification failed:",
                        type(exc).__name__,
                    )

                    results[provider] = "FAIL"

            print()
            print("=" * 65)
            print("STREAMING TOOL SUMMARY")
            print("=" * 65)

            for provider, status in results.items():

                print(provider.upper(), status)

            if "FAIL" in results.values():

                raise SystemExit(1)

    finally:

        await engine.dispose()


if __name__ == "__main__":

    asyncio.run(main())