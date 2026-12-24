"""Inspect one synthetic OpenRouter stream. No retries or tool execution."""
import argparse
import asyncio
import sys

import httpx

from backend.gateway.providers.openrouter_provider import OpenRouterProvider
from backend.gateway.schemas import ChatCompletionRequest
from backend.gateway.streaming.parser import parse_provider_stream
from backend.gateway.streaming.upstream import bounded_stream_lines, extract_usage
from backend.shared.config import get_settings
from scripts.check_openrouter_tools import TOOL


def shape(value):
    if value is None:
        return "null"
    if isinstance(value, (str, list, dict)):
        return f"{type(value).__name__}[{len(value)}]"
    return type(value).__name__


def describe(choice):
    if not isinstance(choice, dict):
        return "invalid-choice", False
    reason = choice.get("finish_reason")
    safe = reason if isinstance(reason, str) and reason in (
        "stop", "length", "tool_calls", "content_filter", "error"
    ) else ("null" if reason is None else "other")
    delta = choice.get("delta")
    fields = ("role", "content", "tool_calls", "function_call", "reasoning",
              "reasoning_details", "refusal", "extra_content", "annotations")
    details = shape(delta)
    if isinstance(delta, dict):
        for key in fields:
            if key in delta:
                details += f" {key}={shape(delta[key])}"
        details += f" other_delta_fields={len(set(delta)-set(fields))}"
    known = {"index", "delta", "finish_reason", "native_finish_reason", "logprobs"}
    return (f"index_zero={choice.get('index', 0) == 0} finish={safe} "
            f"delta={details} other_choice_fields={len(set(choice)-known)}",
            reason is not None)


async def inspect(lines):
    identity = None
    finished = False
    n = 0
    async for data in parse_provider_stream(lines):
        n += 1
        if n > 256:
            raise RuntimeError("Event limit exceeded")
        current = data.get("id"), data.get("model")
        if identity is None:
            identity = current
        choices = data.get("choices")
        usage = extract_usage(data)
        print(f"event={n} after_finish={finished} same_identity={current == identity} "
              f"usage={usage is not None} choices={shape(choices)}")
        if isinstance(choices, list):
            for choice in choices[:3]:
                info, terminal = describe(choice)
                print(" ", info)
                finished |= terminal
    print(f"[DONE] events={n} finish_seen={finished}")


async def main():
    settings = get_settings()
    model = "liquid/lfm-3-1.7b:free"
    request = ChatCompletionRequest(
        model=model, messages=[{"role": "user", "content":
            "Call get_order once for order ORD-1001. After the tool result, "
            "reply with the status and its verification code."}],
        tools=[TOOL], tool_choice="auto", temperature=0.2, max_tokens=1024, stream=True,
    )
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
        provider = OpenRouterProvider(client=client, api_key=settings.openrouter_api_key,
                                      model_name=model)
        headers = provider.build_headers()
        headers["Accept"] = "text/event-stream"
        async with asyncio.timeout(30):
            async with client.stream("POST", provider.endpoint, headers=headers,
                                     json=provider.build_stream_payload(request)) as response:
                print("HTTP", response.status_code)
                response.raise_for_status()
                if response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/event-stream":
                    sys.exit("Expected event stream")
                await inspect(bounded_stream_lines(response.aiter_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    parser.parse_args()
    try:
        asyncio.run(main())
    except Exception as exc:
        sys.exit("Stopped: " + type(exc).__name__)
