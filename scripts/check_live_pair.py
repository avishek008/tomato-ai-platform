"""Local opt-in verification for Tomato's Groq and OpenRouter pair."""
import argparse
import asyncio
import json
import sys
from decimal import Decimal
from uuid import UUID

import httpx

MODELS = {"groq": "openai/gpt-oss-20b", "openrouter": "liquid/lfm-3-1.7b:free"}


class CheckFailed(Exception):
    pass


def require(ok, message):
    if not ok:
        raise CheckFailed(message)


def success(response):
    require(response.status_code == 200, f"Gateway HTTP {response.status_code}")


def parse_stream(response):
    require(response.headers.get("content-type", "").startswith("text/event-stream"),
            "Expected SSE")
    usage = None
    finishes = []
    parts = []
    done = False
    for line in response.iter_lines():
        if not line.startswith("data:"):
            continue
        require(not done, "Data after DONE")
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            continue
        item = json.loads(data)
        require("error" not in item, "Gateway sent a stream error")
        require(usage is None, "Data after usage")
        if item.get("usage") is not None:
            require(item["choices"] == [], "Unexpected choices on usage")
            usage = item["usage"]
        for choice in item["choices"]:
            if choice.get("finish_reason"):
                finishes.append(choice["finish_reason"])
            for delta in choice["delta"].get("tool_calls") or []:
                require(delta["index"] == 0, "Unexpected tool index")
                parts.append(delta)
    require(done and usage and finishes == ["tool_calls"] and parts,
            "Incomplete stream or no tool call")
    return parts, usage


def check_balances(row, provider, usage, previous):
    require(row["provider"] == provider and row["model"] == MODELS[provider],
            "Unexpected database provider or model")
    require(row["status"] == "settled" and row["attempt_number"] == 1,
            "Expected one settled first attempt")
    p, c, t = (usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
    require(all(type(i) is int and i >= 0 for i in (p,c,t)) and p+c == t > 0,
            "Invalid usage")
    require((row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (p,c,t),
            "Reported usage differs from database")
    a, b = row["input_cost_per_million"], row["output_cost_per_million"]
    cost = (a*p+b*c)/Decimal(1000000)
    if provider == "openrouter":
        require(a == b == cost == 0, "Expected zero-cost OpenRouter usage")
    else:
        require(a > 0 and b > 0 and cost > 0, "Expected metered Groq usage")
    require(row["actual_inr"] == cost, "Settlement cost mismatch")
    tokens, spent = previous
    require(row["used_tokens"] == tokens+t and row["spent_inr"] == spent+cost,
            "Team totals mismatch")
    require(row["held_inr"] == row["held_tokens"] == 0, "Outstanding team reservation")
    return tokens+t, spent+cost


async def verify(client):
    from sqlalchemy import text
    from backend.shared.database import AsyncSessionLocal
    from backend.shared.security import hash_api_key
    from backend.gateway.streaming.schemas import StreamToolCallDelta
    from backend.gateway.tools.accumulator import ToolCallAccumulator
    from scripts.check_openrouter_tools import TOOL

    discovery = await client.get("/api/eval/providers")
    success(discovery)
    require(set(discovery.json()["providers"]) == set(MODELS), "Expected Groq and OpenRouter")
    team = await client.post("/api/eval/team", json={"rpm": 10, "budget_inr": 5})
    success(team)
    key = team.json()["api_key"]
    digest = hash_api_key(key)
    previous = (0, Decimal(0))
    for blocked, expected in [("groq", "openrouter"), ("openrouter", "groq")]:
        stream = expected == "openrouter"
        payload = dict(model=MODELS[blocked], temperature=0.2, max_tokens=1024,
                       stream=stream, messages=[{"role":"user","content":"Reply with OK."}])
        if stream:
            payload.update(tools=[TOOL], tool_choice="auto", messages=[{
                "role":"user", "content":"Call get_order once for order ORD-1001. After the tool result, reply with the status and its verification code."}])
        print(f"Skipping {blocked}, expecting {expected}", flush=True)
        r = await client.post("/v1/chat/completions", json=payload, headers={
            "Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={blocked}"})
        rid = r.headers.get("x-tomato-request-id")
        print("HTTP", r.status_code, "request", UUID(rid) if rid else "missing")
        success(r)
        require(rid and r.headers.get("x-tomato-provider") == expected
                and r.headers.get("x-tomato-fallback") == "true", "Fallback headers mismatch")
        if stream:
            parts, usage = parse_stream(r)
            acc = ToolCallAccumulator()
            for part in parts:
                acc.add(StreamToolCallDelta.model_validate(part))
            calls = acc.finalize()
            require(len(calls)==1 and calls[0].function.name=="get_order"
                    and calls[0].function.parsed_arguments()=={"order_id":"ORD-1001"},
                    "Unexpected tool call")
        else:
            result = r.json()
            require(result["choices"][0]["message"]["content"].strip(), "Empty answer")
            usage = result["usage"]
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(text("""
                SELECT r.provider, r.model, r.status, r.attempt_number, r.prompt_tokens,
                       r.completion_tokens, r.total_tokens, r.actual_inr,
                       r.input_cost_per_million, r.output_cost_per_million,
                       u.used_tokens, u.spent_inr, u.reserved_tokens AS held_tokens,
                       u.reserved_inr AS held_inr
                FROM budget_reservations r JOIN team_budget_usage u ON u.team_id=r.team_id
                JOIN api_keys k ON k.id=r.api_key_id AND k.team_id=r.team_id
                WHERE r.request_id=:rid AND k.key_hash=:digest
            """), {"rid":UUID(rid), "digest":digest})).mappings().all()
        require(len(rows)==1, f"Expected one attempt, found {len(rows)}. Inspect reservations.")
        previous = check_balances(rows[0], expected, usage, previous)
        print("PASS", expected, "tokens", usage["total_tokens"], "INR", rows[0]["actual_inr"])
    print("PASS both directions. Team tokens and INR:", *previous)


async def main():
    from backend.shared.database import engine
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8001",
                                     timeout=45, trust_env=False) as client:
            await verify(client)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", required=True, action="store_true")
    parser.parse_args()
    try:
        asyncio.run(main())
    except CheckFailed as exc:
        sys.exit(f"FAIL {exc}")
    except Exception as exc:
        sys.exit(f"FAIL {type(exc).__name__}. Check local settings and server logs.")
