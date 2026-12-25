"""One authenticated gateway request per evaluation case."""
from uuid import UUID

import httpx

from .runner import Invocation, Reply


async def invoke(client, key: str, call: Invocation, *, mode: str) -> Reply:
    if mode not in {"mock", "live"}:
        raise ValueError("Unknown evaluation mode")
    try:
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer " + key, "X-Tomato-Evaluation": mode},
            json=dict(model=call.model, messages=call.messages, temperature=call.temperature,
                      max_tokens=call.max_tokens, stream=False),
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        raise TimeoutError("Gateway timed out") from None
    if response.status_code != 200:
        raise ValueError("Gateway request failed")
    cache = response.headers.get("X-Tomato-Cache")
    fallback = response.headers.get("X-Tomato-Fallback")
    if cache not in {"BYPASS", "HIT"} or fallback not in {"true", "false"}:
        raise ValueError("Invalid gateway headers")
    rid = UUID(response.headers["X-Tomato-Request-ID"])
    if cache == "HIT":
        return Reply(call.model, "", rid, cache_hit=True)
    payload = response.json()
    choice, = payload["choices"]
    return Reply(payload["model"], choice["message"]["content"], rid,
                 fallback=fallback == "true", finish_reason=choice["finish_reason"])
