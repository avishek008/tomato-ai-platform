import asyncio
from time import perf_counter

import httpx

from backend.gateway.providers.gemini_provider import (
    GeminiProvider,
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

    if not settings.gemini_api_key.get_secret_value().strip():

        print("Gemini API key is missing")

        raise SystemExit(1)

    print("=" * 50)
    print("Tomato AI - Gemini Integration Test")
    print("=" * 50)

    print("Model:", settings.gemini_model)

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=False,
    ) as client:

        provider = GeminiProvider(
            client=client,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
        )

        request = ChatCompletionRequest(
            model="auto",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Reply with exactly these words: "
                        "Tomato AI Gemini integration works"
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

            print(
                "Latency:",
                round(latency, 2),
                "ms",
            )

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

                print("No visible output received")

                raise SystemExit(1)

            print("\nGemini inference successful")
            print("Provider adapter verified")

        except httpx.HTTPStatusError as exc:

            response = exc.response

            print("\nHTTP status:", response.status_code)

            try:

                error = response.json().get(
                    "error",
                    {},
                )

                if isinstance(error, dict):

                    print(
                        "Error status:",
                        error.get("status"),
                    )

                    print(
                        "Error code:",
                        error.get("code"),
                    )

                    print(
                        "Error type:",
                        error.get("type"),
                    )

            except ValueError:

                print("Non-JSON error response")

            if response.status_code == 429:

                print(
                    "Check Gemini quota and rate limits"
                )

            elif response.status_code == 403:

                print(
                    "Check project access and API permissions"
                )

            elif response.status_code == 401:

                print(
                    "Check Gemini API credentials"
                )

            elif response.status_code == 404:

                print(
                    "Check model availability"
                )

            elif response.status_code == 400:

                print(
                    "Check request parameters"
                )

            raise SystemExit(1)

        except httpx.TimeoutException:

            print("Gemini request timed out")

            raise SystemExit(1)

        except httpx.RequestError:

            print("Gemini network failure")

            raise SystemExit(1)

        except InvalidProviderResponseError:

            print(
                "Gemini response did not match "
                "our gateway schema"
            )

            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())