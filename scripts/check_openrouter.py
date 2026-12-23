import asyncio
from time import perf_counter

import httpx

from backend.gateway.providers.openrouter_provider import (
    OpenRouterProvider,
)

from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
)

from backend.shared.config import get_settings


async def main():

    settings = get_settings()

    if not settings.openrouter_api_key.get_secret_value().strip():

        raise SystemExit(
            "OpenRouter API key is missing"
        )

    print("=" * 50)
    print("Tomato AI - OpenRouter Integration Test")
    print("=" * 50)

    print("Requested model:", settings.openrouter_model)

    async with httpx.AsyncClient(
        timeout=45,
        follow_redirects=False,
    ) as client:

        provider = OpenRouterProvider(
            client=client,
            api_key=settings.openrouter_api_key,
            model_name=settings.openrouter_model,
        )

        request = ChatCompletionRequest(
            model="auto",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Reply with exactly these words: "
                        "Tomato AI OpenRouter integration works"
                    ),
                }
            ],
            max_tokens=256,
            temperature=0.3,
        )

        start = perf_counter()

        try:

            response = await provider.chat_completion(
                request
            )

            latency = (
                perf_counter() - start
            ) * 1000

            print("\nHTTP status: 200")
            print("Latency:", round(latency, 2), "ms")

            print("Returned model:", response.model)

            content = response.choices[0].message.content

            print("Response:", content)

            print(
                "Finish reason:",
                response.choices[0].finish_reason,
            )

            print("\nToken usage")

            print(
                "Prompt tokens:",
                response.usage.prompt_tokens,
            )

            print(
                "Completion tokens:",
                response.usage.completion_tokens,
            )

            print(
                "Total tokens:",
                response.usage.total_tokens,
            )

            if not content.strip():
                raise SystemExit(
                    "No visible output received"
                )

            print("\nOpenRouter inference successful")
            print("Provider adapter verified")

        except httpx.HTTPStatusError as exc:

            print(
                "HTTP status:",
                exc.response.status_code,
            )

            if exc.response.status_code == 429:
                print("Free model rate limit reached")

            elif exc.response.status_code == 402:
                print("Account credit issue")

            elif exc.response.status_code == 401:
                print("API key authentication failed")

            elif exc.response.status_code == 404:
                print("No suitable model available")

            elif exc.response.status_code == 503:
                print("Provider temporarily unavailable")

            raise SystemExit(1)

        except httpx.TimeoutException:

            raise SystemExit("OpenRouter timeout")

        except httpx.RequestError:

            raise SystemExit("Network failure")

        except InvalidProviderResponseError:

            raise SystemExit(
                "Response did not match gateway schema"
            )


if __name__ == "__main__":
    asyncio.run(main())