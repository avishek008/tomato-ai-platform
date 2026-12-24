"""Opt-in local Tomato gateway smoke check. Creates one evaluation team."""
import argparse
import asyncio
import json
import sys
from decimal import Decimal
from uuid import UUID

import httpx
from jsonschema import Draft202012Validator

MODELS = {"groq": "openai/gpt-oss-20b", "openrouter": "liquid/lfm-3-1.7b:free"}
SCHEMA = {
    "type": "object",
    "properties": {
        "order_id": {"type": "string"},
        "refund_amount": {"type": "integer", "minimum": 0},
        "decision": {"type": "string", "enum": ["approved", "rejected"]},
    },
    "required": ["order_id", "refund_amount", "decision"],
    "additionalProperties": False,
}
EXPECTED = {"order_id": "ORD-1001", "refund_amount": 1299, "decision": "approved"}


class Failure(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Failure(reason)


def check_http(response):
    require(response.status_code == 200, f"Gateway HTTP {response.status_code}")


def verify(result, provider, rows, prior):
    # Up to three initial attempts followed by at most one paid or free repair.
    require(1 <= len(rows) <= 4, "Unexpected attempt count")
    settled = 0
    cost = Decimal(0)
    totals = dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    for i, row in enumerate(rows, 1):
        require(row["attempt_number"] == i, "Non-contiguous attempt numbers")
        require(row["provider"] == provider and row["model"] == MODELS[provider],
                "Unexpected provider or configured model in PostgreSQL")
        if row["status"] == "released":
            require(i <= 2 and settled == 0 and i < len(rows),
                    "Release must precede a successful initial completion")
            require(row["actual_inr"] == 0 and all(row[k] == 0 for k in totals),
                    "Released attempt has missing or nonzero usage or cost")
            continue
        require(row["status"] == "settled", "Unresolved or unknown attempt status")
        settled += 1
        require(settled <= 2, "Too many settled completions")
        for key in totals:
            require(type(row[key]) is int and row[key] >= 0, "Invalid token count")
            totals[key] += row[key]
        p, c = row["prompt_tokens"], row["completion_tokens"]
        require(p + c == row["total_tokens"] > 0, "Inconsistent attempt usage")
        a, b = row["input_cost_per_million"], row["output_cost_per_million"]
        if provider == "openrouter":
            require(a == b == 0, "Expected free OpenRouter pricing")
        else:
            require(a > 0 and b > 0, "Expected metered Groq pricing")
        price = (a*p + b*c) / Decimal(1000000)
        require(price == row["actual_inr"], "Incorrect settlement")
        cost += price
    require(all(result["usage"].get(k) == v for k,v in totals.items()), "API usage mismatch")
    tokens = prior[0] + totals["total_tokens"]
    spent = prior[1] + cost
    require(rows[-1]["used_tokens"] == tokens and rows[-1]["spent_inr"] == spent,
            "Incorrect cumulative team usage")
    require(rows[-1]["reserved_tokens"] == rows[-1]["reserved_inr"] == 0, "Outstanding hold")
    choice = result["choices"][0]
    require(len(result["choices"]) == 1 and choice["finish_reason"] == "stop", "Incomplete output")
    obj = json.loads(choice["message"]["content"])
    require(Draft202012Validator(SCHEMA).is_valid(obj), "Schema mismatch")
    require(obj == EXPECTED, "Valid JSON but unexpected order values")
    return tokens, spent


async def run(client, target):
    from backend.shared.database import AsyncSessionLocal
    from backend.shared.security import hash_api_key
    from sqlalchemy import text

    discovery = await client.get("/api/eval/providers")
    check_http(discovery)
    require(set(discovery.json()["providers"]) == set(MODELS), "Start Groq + OpenRouter")
    created = await client.post("/api/eval/team",json={"rpm":10,"budget_inr":5})
    check_http(created)
    token = created.json()["api_key"]
    prior = (0, Decimal(0))
    for name in (list(MODELS) if target == "both" else [target]):
        other = next(k for k in MODELS if k != name)
        print("Checking", name, flush=True)
        r = await client.post("/v1/chat/completions", headers={
            "Authorization": f"Bearer {token}", "X-Tomato-Chaos": f"fail-provider={other}"
        }, json={
            "model":MODELS[name], "temperature":0.1, "stream":False, "max_tokens":1024,
            "messages":[{"role":"user","content":
                "Return the synthetic record as JSON. Order ORD-1001 has an approved "
                "refund of 1299 INR. Use order_id, decision and refund_amount."}],
            "response_format":{"type":"json_schema","json_schema":{
                "name":"refund_record","schema":SCHEMA,"strict":True}},
        })
        rid = r.headers.get("x-tomato-request-id")
        print("HTTP", r.status_code, "request", UUID(rid) if rid else "missing")
        check_http(r)
        require(rid and r.headers.get("x-tomato-provider") == name
                and r.headers.get("x-tomato-fallback") == "false", "Unexpected routing")
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(text("""
                SELECT r.attempt_number,r.provider,r.model,r.status,r.prompt_tokens,
                       r.completion_tokens,r.total_tokens,r.input_cost_per_million,
                       r.output_cost_per_million,r.actual_inr,u.used_tokens,u.spent_inr,
                       u.reserved_tokens,u.reserved_inr
                FROM budget_reservations r
                JOIN api_keys k ON k.id=r.api_key_id AND k.team_id=r.team_id
                JOIN team_budget_usage u ON u.team_id=r.team_id
                WHERE r.request_id=:rid AND k.key_hash=:digest
                ORDER BY r.attempt_number
            """), {"rid":UUID(rid),"digest":hash_api_key(token)})).mappings().all()
        for row in rows:
            print("Attempt", row["attempt_number"], row["status"], "INR", row["actual_inr"])
        prior = verify(r.json(),name,rows,prior)
        print("PASS",name,"team tokens",prior[0],"team INR",prior[1])


async def main(target):
    from backend.shared.database import engine
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8001", timeout=50,
                                     follow_redirects=False, trust_env=False) as client:
            await run(client,target)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    parser.add_argument("--provider",choices=["groq","openrouter","both"],default="both")
    try:
        asyncio.run(main(parser.parse_args().provider))
    except Failure as exc:
        sys.exit(f"FAIL {exc}")
    except Exception as exc:
        sys.exit(f"FAIL {type(exc).__name__}. Check local settings and gateway logs.")
