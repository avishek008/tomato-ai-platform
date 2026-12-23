import asyncio
from time import perf_counter

import httpx

from backend.shared.config import get_settings


async def check_inference(
    client: httpx.AsyncClient,
    provider: str,
    endpoint: str,
    model: str,
    api_key: str,
) -> bool:

    print(f"\n{'=' * 50}")
    print(f"Provider: {provider}")
    print(f"Model: {model}")
    print(f"{'=' * 50}")

    if not api_key.strip():

        print("API key missing")

        return False

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Reply with exactly these words: "
                    "Tomato AI Gateway is working"
                ),
            }
        ],
        "max_completion_tokens": 256,
        "stream": False,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    start = perf_counter()

    try:

        response = await client.post(
            endpoint,
            headers=headers,
            json=payload,
        )

        latency_ms = (
            perf_counter() - start
        ) * 1000

        print("HTTP status:", response.status_code)
        print("Latency:", round(latency_ms, 2), "ms")

        if response.status_code != 200:

            try:
                error = response.json().get(
                    "error",
                    {},
                )

                if isinstance(error, dict):

                    print(
                        "Error type:",
                        error.get("type"),
                    )

                    print(
                        "Error code:",
                        error.get("code"),
                    )

            except ValueError:
                print("Non-JSON provider error")

            return False

        data = response.json()

        choice = data["choices"][0]

        content = choice["message"].get("content")

        usage = data.get("usage")

        print("Returned model:", data.get("model"))
        print("Response:", content)
        print("Finish reason:", choice.get("finish_reason"))

        if not isinstance(usage, dict):

            print("Provider usage information missing")

            return False

        prompt_tokens = usage.get("prompt_tokens")

        completion_tokens = usage.get(
            "completion_tokens"
        )

        total_tokens = usage.get("total_tokens")

        print("\nToken usage")

        print("Prompt tokens:", prompt_tokens)
        print("Completion tokens:", completion_tokens)
        print("Total tokens:", total_tokens)

        counts = (
            prompt_tokens,
            completion_tokens,
            total_tokens,
        )

        if not all(
            type(value) is int and value >= 0
            for value in counts
        ):

            print("Invalid token counts")

            return False

        if total_tokens != (
            prompt_tokens + completion_tokens
        ):

            print("Token counts are inconsistent")

            return False

        if not isinstance(content, str) or not content.strip():

            print("Provider returned no visible text")

            return False

        print("\nInference successful")
        print("Token accounting verified")

        return True

    except httpx.TimeoutException:

        print("Provider timeout")

        return False

    except httpx.RequestError:

        print("Provider network failure")

        return False

    except (KeyError, IndexError, ValueError, TypeError):

        print("Unexpected provider response format")

        return False


async def main():

    settings = get_settings()

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=False,
    ) as client:

        openai_success = await check_inference(
            client=client,
            provider="OpenAI",
            endpoint=(
                "https://api.openai.com"
                "/v1/chat/completions"
            ),
            model="gpt-4.1-mini",
            api_key=(
                settings.openai_api_key
                .get_secret_value()
            ),
        )

        groq_success = await check_inference(
            client=client,
            provider="Groq",
            endpoint=(
                "https://api.groq.com"
                "/openai/v1/chat/completions"
            ),
            model="openai/gpt-oss-20b",
            api_key=(
                settings.groq_api_key
                .get_secret_value()
            ),
        )

    print("\n" + "=" * 50)
    print("INFERENCE SUMMARY")
    print("=" * 50)

    print(
        "OpenAI:",
        "PASS" if openai_success else "FAIL",
    )

    print(
        "Groq:",
        "PASS" if groq_success else "FAIL",
    )

    if not all(
        [openai_success, groq_success]
    ):
        raise SystemExit(1)

    print("\nBoth providers completed inference")


if __name__ == "__main__":
    asyncio.run(main())