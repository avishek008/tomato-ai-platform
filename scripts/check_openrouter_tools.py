"""Opt-in direct adapter probe using synthetic data and no real tools."""
import argparse
import asyncio
import sys
from time import monotonic

import httpx

from backend.gateway.providers.openrouter_provider import OpenRouterProvider
from backend.gateway.schemas import ChatCompletionRequest
from backend.gateway.tools.accumulator import ToolCallAccumulator
from backend.shared.config import get_settings
from backend.gateway.providers.openai_compatible import (
    InvalidProviderResponseError,
)

TOOL = {
    "type": "function",
    "function": {
        "name": "get_order",
        "description": "Look up the status of an order.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
}


class CheckError(Exception):
    pass


def check(ok, message):
    if not ok:
        raise CheckError(message)


def report(usage, started):
    check(usage is not None, "Missing usage")
    check(usage.total_tokens == usage.prompt_tokens + usage.completion_tokens > 0,
          "Invalid token accounting")
    print(f"tokens={usage.total_tokens} elapsed={monotonic()-started:.2f}s")


async def probe(provider, model, stream, timeout):
    messages = [{"role": "user", "content":
                 "Call get_order once for order ORD-1001. After the tool result, "
                 "reply with the status and its verification code."}]
    request = ChatCompletionRequest(
        model=model, messages=messages, tools=[TOOL], tool_choice="auto",
        temperature=0.2, max_tokens=1024, stream=stream,
    )
    print("Streaming tool call" if stream else "Non-streaming tool call", flush=True)
    started = monotonic()
    async with asyncio.timeout(timeout):
        if stream:
            accumulator = ToolCallAccumulator()
            reason = usage = None
            first = True
            async for chunk in provider.stream_chat_completion(request):
                if first:
                    print(f"first chunk={monotonic()-started:.2f}s")
                    first = False
                if chunk.usage is not None:
                    check(usage is None, "Duplicate usage")
                    usage = chunk.usage
                for choice in chunk.choices:
                    for delta in choice.delta.tool_calls or []:
                        accumulator.add(delta)
                    if choice.finish_reason:
                        reason = choice.finish_reason
            check(reason == "tool_calls", "Expected tool_calls finish reason")
            calls = accumulator.finalize()
        else:
            response = await provider.chat_completion(request)
            choice = response.choices[0]
            check(choice.finish_reason == "tool_calls", "Expected tool_calls finish reason")
            calls = choice.message.tool_calls or []
            usage = response.usage

    report(usage, started)
    check(len(calls) == 1, "Expected a single tool call")
    call = calls[0]
    check(call.function.name == "get_order", "Unexpected tool")
    check(call.function.parsed_arguments() == {"order_id": "ORD-1001"},
          "Unexpected arguments")
    print("Validated get_order. Sending synthetic result.")
    messages.extend([
        {"role": "assistant", "content": None,
         "tool_calls": [call.model_dump(mode="json", exclude_none=True)]},
        {"role": "tool", "tool_call_id": call.id,
         "content": '{"status":"delivered","verification_code":"ZK824"}'},
    ])
    follow = ChatCompletionRequest(
        model=model, messages=messages, tools=[TOOL], tool_choice="none",
        max_tokens=1024, temperature=0.2, stream=False,
    )
    started = monotonic()
    async with asyncio.timeout(timeout):
        response = await provider.chat_completion(follow)
    report(response.usage, started)
    choice = response.choices[0]
    answer = (choice.message.content or "").lower()
    check(choice.finish_reason == "stop" and not choice.message.tool_calls
          and "delivered" in answer and "zk824" in answer, "Tool result follow-up failed")
    print("PASS")


async def main(args):
    settings = get_settings()
    model = args.model.strip()
    check(model.endswith(":free") and len(model) > 5 and "," not in model,
          "Use a single pinned :free model")
    check(bool(settings.openrouter_api_key.get_secret_value().strip()), "Missing key")
    print("Model", model)
    async with httpx.AsyncClient(timeout=args.timeout, trust_env=False,
                                 follow_redirects=False) as client:
        provider = OpenRouterProvider(client=client, api_key=settings.openrouter_api_key,
                                      model_name=model)
        for mode in ("stream", "plain"):
            if args.mode in (mode, "both"):
                await probe(provider, model, mode == "stream", args.timeout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", required=True, action="store_true")
    parser.add_argument("--model", required=True)
    parser.add_argument("--mode", choices=["stream", "plain", "both"], default="stream")
    parser.add_argument("--timeout", type=int, default=10, choices=range(1, 61))
    try:
        asyncio.run(main(parser.parse_args()))
    except httpx.HTTPStatusError as exc:
        sys.exit(f"FAIL upstream HTTP {exc.response.status_code}")
    except CheckError as exc:

        sys.exit(f"FAIL {exc}")

    except InvalidProviderResponseError as exc:

        known_errors = {
            "Invalid provider streaming chunk",
            "Invalid provider streaming usage",
            "Invalid streaming delta",
            "Provider stream identity changed",
            "Provider stream has no token usage",
            "Provider stream has no finish reason",
            "Provider stream ended without [DONE]",
            "Provider returned an empty stream",
            "Invalid provider streaming JSON",
            "Missing streaming tool call index",
            "Invalid streaming tool calls",
            "Invalid streaming tool call",
            "Provider sent content after completion",
            "Expected an SSE provider response",
            "Upstream provider reported a streaming error",
            "Legacy function_call streaming is unsupported",
            "Invalid provider completion response",
            "Unexpected streaming choice index",
            "Multiple streaming choices are unsupported",
            "Provider stream is missing choices",
        }

        reason = str(exc)

        if reason not in known_errors:

            reason = "Unclassified provider protocol error"

        print(
            "Error type:",
            type(exc).__name__,
        )

        print(
            "Validation reason:",
            reason,
        )

        sys.exit(1)

    except Exception as exc:

        sys.exit(
            f"FAIL {type(exc).__name__}"
        )