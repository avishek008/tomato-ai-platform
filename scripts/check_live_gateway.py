import argparse
import asyncio
import time

from uuid import UUID

import httpx

from sqlalchemy import select

from backend.shared.database import (
    AsyncSessionLocal,
    engine,
)

from backend.shared.models import (
    BudgetReservation,
    TeamBudgetUsage,
)

from backend.gateway.budgets.calculator import (
    budget_calculator,
)

from backend.gateway.routing.metadata import (
    ProviderMetadata,
)


BASE_URL = "http://127.0.0.1:8001"

CHAT_URL = "/v1/chat/completions"

TEAM_URL = "/api/eval/team"

PROVIDERS_URL = "/api/eval/providers"


def parse_arguments():

    parser = argparse.ArgumentParser(
        description="Tomato AI live gateway verification"
    )

    parser.add_argument(
        "--run-live",
        action="store_true",
        help="Enable real provider inference",
    )

    return parser.parse_args()


def heading(title):

    print()
    print("=" * 65)
    print(title)
    print("=" * 65)


async def check_gateway(client):

    heading("Gateway health and readiness")

    health = await client.get("/health")

    health.raise_for_status()

    print("Health:", health.json())

    ready = await client.get("/ready")

    ready.raise_for_status()

    print("Readiness:", ready.json())

    providers = await client.get(PROVIDERS_URL)

    providers.raise_for_status()

    names = providers.json()["providers"]

    print("Providers:", names)

    if set(names) != {"groq", "gemini"}:
        raise RuntimeError(
            "Expected the Groq and Gemini live runtime"
        )

    print("Live runtime verified")


async def create_team(client, budget_inr):

    response = await client.post(
        TEAM_URL,
        json={
            "rpm": 30,
            "budget_inr": budget_inr,
        },
    )

    response.raise_for_status()

    api_key = response.json()["api_key"]

    return {
        "Authorization": f"Bearer {api_key}"
    }


async def fetch_reservations(request_id):

    async with AsyncSessionLocal() as session:

        statement = (
            select(BudgetReservation)
            .where(
                BudgetReservation.request_id
                == UUID(request_id)
            )
            .order_by(
                BudgetReservation.attempt_number
            )
        )

        result = await session.execute(statement)

        return result.scalars().all()


async def verify_accounting(
    request_id,
    provider_name,
    usage,
):

    reservations = await fetch_reservations(
        request_id
    )

    if not reservations:

        raise RuntimeError(
            "No budget reservation found"
        )

    print("Provider attempts:", len(reservations))

    for reservation in reservations:

        print(
            "Attempt:",
            reservation.attempt_number,
            "| Provider:",
            reservation.provider,
            "| Status:",
            reservation.status,
        )

    settled = [
        reservation
        for reservation in reservations
        if reservation.status == "settled"
    ]

    if len(settled) != 1:

        raise RuntimeError(
            "Expected exactly one settled reservation"
        )

    reservation = settled[0]

    if reservation.provider != provider_name:

        raise RuntimeError(
            "Provider accounting mismatch"
        )

    if (
        reservation.prompt_tokens
        != usage["prompt_tokens"]
        or reservation.completion_tokens
        != usage["completion_tokens"]
        or reservation.total_tokens
        != usage["total_tokens"]
    ):

        raise RuntimeError(
            "Token accounting mismatch"
        )

    snapshot = ProviderMetadata(
        name=reservation.provider,
        model=reservation.model,
        input_cost_per_million=(
            reservation.input_cost_per_million
        ),
        output_cost_per_million=(
            reservation.output_cost_per_million
        ),
        latency_ms=0.0,
        quality_score=0.0,
    )

    calculated = (
        budget_calculator.calculate_actual_usage(
            provider=snapshot,
            prompt_tokens=usage["prompt_tokens"],
            completion_tokens=usage["completion_tokens"],
            total_tokens=usage["total_tokens"],
        )
    )

    if (
        reservation.actual_inr
        != calculated.actual_cost_inr
    ):

        raise RuntimeError(
            "INR accounting mismatch"
        )

    print("Reserved INR:", reservation.reserved_inr)

    print("Actual INR:", reservation.actual_inr)

    if (
        reservation.actual_inr
        > reservation.reserved_inr
    ):
        print(
            "WARNING: Actual INR exceeded reservation"
        )

    if (
        reservation.total_tokens
        > reservation.reserved_tokens
    ):
        print(
            "WARNING: Actual tokens exceeded reservation"
        )

    async with AsyncSessionLocal() as session:

        statement = select(
            TeamBudgetUsage
        ).where(
            TeamBudgetUsage.team_id
            == reservation.team_id
        )

        result = await session.execute(statement)

        balance = result.scalar_one()

        print("Team spent INR:", balance.spent_inr)

        print("Team used tokens:", balance.used_tokens)

        print(
            "Outstanding reserved INR:",
            balance.reserved_inr,
        )

        print(
            "Outstanding reserved tokens:",
            balance.reserved_tokens,
        )

    print("Token accounting verified")

    print("INR calculation verified")


async def verify_zero_budget(client):

    heading("Zero budget enforcement")

    headers = await create_team(
        client,
        budget_inr=0,
    )

    response = await client.post(
        CHAT_URL,
        headers=headers,
        json={
            "model": "auto",
            "messages": [
                {
                    "role": "user",
                    "content": "Reply only with OK.",
                }
            ],
            "max_tokens": 32,
            "stream": False,
        },
    )

    print("HTTP status:", response.status_code)

    if response.status_code != 429:

        raise RuntimeError(
            "Zero-budget request was not rejected"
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
            "Rejected request created a reservation"
        )

    print("Zero budget enforcement verified")


async def run_completion(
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

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Reply with exactly these words: "
                    "Tomato AI Gateway is operational."
                ),
            }
        ],
        "temperature": 0.2,
        "max_tokens": 512,
        "stream": False,
    }

    start = time.perf_counter()

    response = await client.post(
        CHAT_URL,
        headers=request_headers,
        json=payload,
    )

    elapsed = (
        time.perf_counter() - start
    ) * 1000

    print("HTTP status:", response.status_code)

    print("Latency:", round(elapsed, 2), "ms")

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

    body = response.json()

    provider_name = response.headers[
        "X-Tomato-Provider"
    ]

    fallback = response.headers[
        "X-Tomato-Fallback"
    ]

    request_id = response.headers[
        "X-Tomato-Request-ID"
    ]

    UUID(request_id)

    usage = body["usage"]

    choice = body["choices"][0]

    print("Request ID:", request_id)

    print("Requested model:", model)

    print("Selected provider:", provider_name)

    print("Returned model:", body["model"])

    print("Fallback:", fallback)

    print(
        "Response:",
        choice["message"]["content"],
    )

    print(
        "Finish reason:",
        choice["finish_reason"],
    )

    print("Prompt tokens:", usage["prompt_tokens"])

    print(
        "Completion tokens:",
        usage["completion_tokens"],
    )

    print("Total tokens:", usage["total_tokens"])

    if provider_name != expected_provider:

        raise RuntimeError(
            f"Expected {expected_provider}, "
            f"received {provider_name}"
        )

    if fallback != str(expected_fallback).lower():

        raise RuntimeError(
            "Unexpected fallback header"
        )

    if not choice["message"]["content"].strip():

        raise RuntimeError(
            "Provider returned empty content"
        )

    if usage["total_tokens"] != (
        usage["prompt_tokens"]
        + usage["completion_tokens"]
    ):

        raise RuntimeError(
            "Inconsistent provider token usage"
        )

    await verify_accounting(
        request_id,
        provider_name,
        usage,
    )

    print("RESULT: PASS")


async def main():

    args = parse_arguments()

    try:

        async with httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=60,
            trust_env=False,
        ) as client:

            await check_gateway(client)

            if not args.run_live:

                print()
                print(
                    "Read-only checks complete."
                )

                print(
                    "Use --run-live to enable inference."
                )

                return

            await verify_zero_budget(client)

            headers = await create_team(
                client,
                budget_inr=1,
            )

            scenarios = [
                {
                    "title": "Automatic cheapest routing",
                    "model": "auto",
                    "expected_provider": "groq",
                    "expected_fallback": False,
                },
                {
                    "title": "Explicit Gemini selection",
                    "model": "gemini-3.1-flash-lite",
                    "expected_provider": "gemini",
                    "expected_fallback": False,
                },
                {
                    "title": "Explicit Groq selection",
                    "model": "openai/gpt-oss-20b",
                    "expected_provider": "groq",
                    "expected_fallback": False,
                },
                {
                    "title": "Groq to Gemini fallback",
                    "model": "auto",
                    "expected_provider": "gemini",
                    "expected_fallback": True,
                    "failed_provider": "groq",
                },
                {
                    "title": "Gemini to Groq fallback",
                    "model": "gemini-3.1-flash-lite",
                    "expected_provider": "groq",
                    "expected_fallback": True,
                    "failed_provider": "gemini",
                },
            ]

            for scenario in scenarios:

                await run_completion(
                    client,
                    headers,
                    **scenario,
                )

            heading("LIVE GATEWAY VERIFICATION COMPLETE")

            print("Provider discovery: PASS")
            print("Authentication: PASS")
            print("Budget rejection: PASS")
            print("Automatic routing: PASS")
            print("Explicit model selection: PASS")
            print("Bidirectional chaos fallback: PASS")
            print("Token accounting: PASS")
            print("INR accounting: PASS")

    finally:

        await engine.dispose()


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except httpx.ConnectError:

        print(
            "Cannot connect to the live gateway "
            "on port 8001."
        )

        raise SystemExit(1)

    except httpx.TimeoutException:

        print("Gateway request timed out.")

        raise SystemExit(1)

    except RuntimeError as exc:

        print("Verification failed:", exc)

        raise SystemExit(1)