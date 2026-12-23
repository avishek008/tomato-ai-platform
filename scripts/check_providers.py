import asyncio

import httpx

from backend.shared.config import get_settings


async def check_provider(
    client: httpx.AsyncClient,
    name: str,
    url: str,
    api_key: str,
) -> bool:

    if not api_key.strip():

        print(f"{name}: API key missing")

        return False

    try:

        response = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
            },
        )

        print(f"\n--- {name} ---")

        print("HTTP status:", response.status_code)

        if response.status_code == 401:

            print("Authentication failed")

            return False

        if response.status_code == 403:

            print("Access denied")

            return False

        if response.status_code == 429:

            print("Rate limit or quota issue")

            return False

        if response.status_code != 200:

            print("Provider request failed")

            return False

        data = response.json()

        models = sorted(
            item["id"]
            for item in data.get("data", [])
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
        )

        print("Authentication successful")

        print("Available models:", len(models))

        print("\nModel IDs:")

        for model in models:
            print(f"  - {model}")

        return True

    except httpx.TimeoutException:

        print(f"{name}: Connection timeout")

        return False

    except httpx.RequestError:

        print(f"{name}: Network connection failed")

        return False

    except ValueError:

        print(f"{name}: Invalid JSON response")

        return False


async def main():

    settings = get_settings()

    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=False,
    ) as client:

        openai_ok = await check_provider(
            client=client,
            name="OpenAI",
            url="https://api.openai.com/v1/models",
            api_key=(
                settings.openai_api_key
                .get_secret_value()
            ),
        )

        groq_ok = await check_provider(
            client=client,
            name="Groq",
            url="https://api.groq.com/openai/v1/models",
            api_key=(
                settings.groq_api_key
                .get_secret_value()
            ),
        )

    print("\n--- Connectivity Summary ---")

    print(
        "OpenAI:",
        "CONNECTED" if openai_ok else "FAILED",
    )

    print(
        "Groq:",
        "CONNECTED" if groq_ok else "FAILED",
    )

    if not all([openai_ok, groq_ok]):
        raise SystemExit(1)

    print("\nBoth providers are reachable")


if __name__ == "__main__":
    asyncio.run(main())