import argparse
import asyncio
import json
import time

from uuid import UUID

import httpx

from backend.shared.database import engine

from scripts.check_live_gateway import (
    BASE_URL,
    CHAT_URL,
    check_gateway,
    create_team,
    fetch_reservations,
    verify_accounting,
)


def heading(title):

    print()
    print("=" * 65)
    print(title)
    print("=" * 65)


def make_payload(model):

    return {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Explain the purpose of an AI gateway "
                    "in two short sentences."
                ),
            }
        ],
        "max_tokens": 512,
        "temperature": 0.2,
        "stream": True,
    }


async def run_stream(
    client,
    headers,
    *,
    title,
    model,
    expected_provider,
    expected_fallback,
    failed_provider=None,
):

    heading(title)

    request_headers = dict(headers)

    if failed_provider:

        request_headers["X-Tomato-Chaos"] = (
            f"fail-provider={failed_provider}"
        )

    payload = make_payload(model)

    start = time.perf_counter()

    first_content = None

    content_count = 0

    event_count = 0

    usage = None

    finish_reason = None

    done = False

    async with client.stream(
        "POST",
        CHAT_URL,
        headers=request_headers,
        json=payload,
    ) as response:

        print("HTTP status:", response.status_code)

        if response.status_code != 200:

            print(
                "Request ID:",
                response.headers.get(
                    "X-Tomato-Request-ID"
                ),
            )

            raise RuntimeError(
                f"Gateway returned HTTP {response.status_code}"
            )

        content_type = response.headers.get(
            "content-type",
            "",
        )

        if not content_type.startswith(
            "text/event-stream"
        ):

            raise RuntimeError(
                "Expected an SSE response"
            )

        provider = response.headers[
            "X-Tomato-Provider"
        ]

        fallback = response.headers[
            "X-Tomato-Fallback"
        ]

        request_id = response.headers[
            "X-Tomato-Request-ID"
        ]

        UUID(request_id)

        print("Provider:", provider)

        print("Fallback:", fallback)

        print("Request ID:", request_id)

        print(
            "Rate limit remaining:",
            response.headers.get(
                "X-RateLimit-Remaining"
            ),
        )

        print("\nSTREAMING RESPONSE\n")

        async for line in response.aiter_lines():

            if not line.startswith("data: "):
                continue

            data = line[6:]

            if data == "[DONE]":

                done = True

                break

            event = json.loads(data)

            event_count += 1

            if "error" in event:

                raise RuntimeError(
                    event["error"].get(
                        "code",
                        "stream_error",
                    )
                )

            for choice in event.get("choices", []):

                delta = choice.get("delta", {})

                content = delta.get("content")

                if content:

                    if first_content is None:

                        first_content = (
                            time.perf_counter()
                        )

                    content_count += 1

                    print(
                        content,
                        end="",
                        flush=True,
                    )

                if choice.get("finish_reason"):

                    finish_reason = choice[
                        "finish_reason"
                    ]

            if event.get("usage") is not None:

                if usage is not None:

                    raise RuntimeError(
                        "Duplicate usage event"
                    )

                usage = event["usage"]

    elapsed = time.perf_counter() - start

    print("\n")

    print("Total events:", event_count)

    print("Content events:", content_count)

    print("Finish reason:", finish_reason)

    print("DONE received:", done)

    if first_content is not None:

        print(
            "Time to first content:",
            round(
                (first_content - start) * 1000,
                2,
            ),
            "ms",
        )

    print(
        "Total latency:",
        round(elapsed * 1000, 2),
        "ms",
    )

    if provider != expected_provider:

        raise RuntimeError(
            f"Expected {expected_provider}, received {provider}"
        )

    if fallback != str(expected_fallback).lower():

        raise RuntimeError(
            "Incorrect fallback header"
        )

    if not done:

        raise RuntimeError(
            "Missing DONE marker"
        )

    if first_content is None:

        raise RuntimeError(
            "No visible content received"
        )

    if finish_reason is None:

        raise RuntimeError(
            "Missing finish reason"
        )

    if usage is None:

        raise RuntimeError(
            "Missing usage information"
        )

    print("Prompt tokens:", usage["prompt_tokens"])

    print(
        "Completion tokens:",
        usage["completion_tokens"],
    )

    print("Total tokens:", usage["total_tokens"])

    if usage["total_tokens"] != (
        usage["prompt_tokens"]
        + usage["completion_tokens"]
    ):

        raise RuntimeError(
            "Inconsistent usage totals"
        )

    await verify_accounting(
        request_id,
        provider,
        usage,
    )

    print("RESULT: PASS")


async def verify_zero_budget(client):

    heading("Streaming zero-budget enforcement")

    headers = await create_team(
        client,
        budget_inr=0,
    )

    response = await client.post(
        CHAT_URL,
        headers=headers,
        json=make_payload("auto"),
    )

    print("HTTP status:", response.status_code)

    if response.status_code != 429:

        raise RuntimeError(
            "Expected HTTP 429"
        )

    detail = response.json()["detail"]

    print("Error code:", detail["code"])

    if detail["code"] != "inr_budget_exceeded":

        raise RuntimeError(
            "Unexpected budget error"
        )

    request_id = response.headers[
        "X-Tomato-Request-ID"
    ]

    reservations = await fetch_reservations(
        request_id
    )

    if reservations:

        raise RuntimeError(
            "Rejected stream created a reservation"
        )

    print("RESULT: PASS")


async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--run-live",
        action="store_true",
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

            await verify_zero_budget(client)

            headers = await create_team(
                client,
                budget_inr=1,
            )

            scenarios = [
                {
                    "title": "Groq automatic streaming",
                    "model": "auto",
                    "expected_provider": "groq",
                    "expected_fallback": False,
                },
                {
                    "title": "Gemini explicit streaming",
                    "model": "gemini-3.1-flash-lite",
                    "expected_provider": "gemini",
                    "expected_fallback": False,
                },
                {
                    "title": "Groq to Gemini streaming fallback",
                    "model": "auto",
                    "expected_provider": "gemini",
                    "expected_fallback": True,
                    "failed_provider": "groq",
                },
                {
                    "title": "Gemini to Groq streaming fallback",
                    "model": "gemini-3.1-flash-lite",
                    "expected_provider": "groq",
                    "expected_fallback": True,
                    "failed_provider": "gemini",
                },
            ]

            for scenario in scenarios:

                await run_stream(
                    client,
                    headers,
                    **scenario,
                )

            heading("LIVE STREAMING VERIFICATION COMPLETE")

            print("Authentication: PASS")
            print("Groq streaming: PASS")
            print("Gemini streaming: PASS")
            print("Streaming fallback: PASS")
            print("Budget rejection: PASS")
            print("Token accounting: PASS")
            print("INR settlement: PASS")

    finally:

        await engine.dispose()


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except httpx.ConnectError:

        print(
            "Cannot connect to the gateway on port 8001"
        )

        raise SystemExit(1)

    except httpx.TimeoutException:

        print("Gateway request timed out")

        raise SystemExit(1)

    except RuntimeError as exc:

        print("\nVerification failed:", exc)

        raise SystemExit(1)