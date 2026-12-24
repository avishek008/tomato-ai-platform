import argparse
import asyncio
import time

from contextlib import aclosing

import httpx

from backend.shared.config import get_settings

from backend.gateway.providers.groq_provider import (
    GroqProvider,
)

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)


async def check_provider(
    name,
    provider,
):

    print()
    print("=" * 60)
    print("Provider:", name)
    print("Model:", provider.model_name)
    print("=" * 60)

    request = ChatCompletionRequest(
        model=provider.model_name,
        messages=[
            {
                "role": "user",
                "content": (
                    "Explain what an AI gateway does "
                    "in exactly one short sentence."
                ),
            }
        ],
        temperature=0.2,
        max_tokens=512,
        stream=True,
    )

    start = time.perf_counter()

    first_content_time = None

    usage = None

    finish_reason = None

    chunks = 0

    content_chunks = 0

    print("\nResponse:\n")

    try:

        async with asyncio.timeout(45):

            async with aclosing(
                provider.stream_chat_completion(
                    request
                )
            ) as stream:

                async for chunk in stream:

                    chunks += 1

                    for choice in chunk.choices:

                        content = choice.delta.content

                        if content:

                            if first_content_time is None:

                                first_content_time = (
                                    time.perf_counter()
                                )

                            content_chunks += 1

                            print(
                                content,
                                end="",
                                flush=True,
                            )

                        if choice.finish_reason:

                            finish_reason = (
                                choice.finish_reason
                            )

                    if chunk.usage is not None:

                        usage = chunk.usage

    except httpx.HTTPStatusError as exc:

        print(
            "\nHTTP status:",
            exc.response.status_code,
        )

        print("RESULT: FAIL")

        return False

    except InvalidProviderResponseError as exc:

        print("\nProtocol error:", str(exc))

        print("RESULT: FAIL")

        return False

    except (TimeoutError, httpx.TransportError) as exc:

        print(
            "\nTransport error:",
            type(exc).__name__,
        )

        print("RESULT: FAIL")

        return False

    elapsed = time.perf_counter() - start

    print("\n")

    print("Total chunks:", chunks)

    print("Content chunks:", content_chunks)

    print("Finish reason:", finish_reason)

    if first_content_time is not None:

        print(
            "Time to first content:",
            round(
                (first_content_time - start) * 1000,
                2,
            ),
            "ms",
        )

    print(
        "Total latency:",
        round(elapsed * 1000, 2),
        "ms",
    )

    if usage is None:

        print("Missing usage")

        return False

    print("Prompt tokens:", usage.prompt_tokens)

    print(
        "Completion tokens:",
        usage.completion_tokens,
    )

    print("Total tokens:", usage.total_tokens)

    if content_chunks == 0:

        print("No visible content received")

        return False

    print("RESULT: PASS")

    return True


async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--run-live",
        action="store_true",
    )

    args = parser.parse_args()

    if not args.run_live:

        print(
            "Use --run-live to enable provider inference."
        )

        return

    settings = get_settings()

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(
            40,
            connect=5,
        ),
        trust_env=False,
        follow_redirects=False,
    ) as client:

        providers = {
            "Groq": GroqProvider(
                client=client,
                api_key=settings.groq_api_key,
                model_name=settings.groq_model,
            ),

            "Gemini": GeminiProvider(
                client=client,
                api_key=settings.gemini_api_key,
                model_name=settings.gemini_model,
            ),
        }

        results = {}

        for name, provider in providers.items():

            results[name] = await check_provider(
                name,
                provider,
            )

        print()
        print("=" * 60)
        print("STREAMING VERIFICATION SUMMARY")
        print("=" * 60)

        for name, success in results.items():

            print(
                name,
                "PASS" if success else "FAIL",
            )

        if not all(results.values()):

            raise SystemExit(1)


if __name__ == "__main__":

    asyncio.run(main())