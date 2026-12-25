"""Local HTTP smoke benchmark. Requires a development database and Redis."""
import argparse
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID

from scripts.check_evaluation_e2e import CheckError, check, request, server

SAMPLES = 20


def describe(samples, elapsed):
    """Nearest-rank percentiles of client wall time in ms."""
    ordered = sorted(samples)
    n = len(ordered)
    check(n > 0 and elapsed > 0, "Empty benchmark")
    return dict(p50=ordered[(50*n-1)//100], p95=ordered[(95*n-1)//100],
                maximum=ordered[-1], rps=n/elapsed)


def invoke(client, index):
    marker = f"benchmark sample {index}"
    start = time.perf_counter()
    response = client.post("/v1/chat/completions",
        headers={"X-Tomato-Evaluation": "mock"},
        json={"model": "mock-model", "messages": [{"role": "user", "content": marker}],
              "temperature": 0, "max_tokens": 32})
    duration = (time.perf_counter()-start)*1000
    check(response.status_code == 200, f"Sample {index} returned HTTP {response.status_code}")
    payload = response.json()
    check(payload["model"] == "mock-model" and
          payload["choices"][0]["message"]["content"] == "Mock response: " + marker,
          "Unexpected mock response")
    check(response.headers.get("X-Tomato-Cache") == "BYPASS", "Cache was not bypassed")
    rid = str(UUID(response.headers["X-Tomato-Request-ID"]))
    return rid, payload["usage"], duration


def reconcile(samples, attempts, traces, balance, key_id):
    usage = {rid: tokens for rid, tokens, _ in samples}
    check(len(usage) == len(samples), "Duplicate request IDs")
    for name, rows in (("trace", traces), ("reservation", attempts)):
        check(len(rows) == len(usage) and {r["request_id"] for r in rows} == set(usage),
              f"Missing, extra or duplicate {name} IDs")
    for row in traces:
        check(row["outcome"] == "success" and row["http_status"] == 200 and
              row["provider"] == "mock-primary" and row["cache"] == "BYPASS" and
              not row["fallback"] and not row["streaming"] and row["attempts"] == 1,
              "Unexpected trace")
    total = 0
    spend = Decimal(0)
    for a in attempts:
        check(a["api_key_id"] == key_id and a["status"] == "settled" and
              a["provider"] == "mock-primary" and a["attempt_number"] == 1 and
              a["model"] == "mock-model", "Unexpected settlement")
        tokens = usage[a["request_id"]]
        check(all(a[k] == tokens[k] for k in ("prompt_tokens","completion_tokens","total_tokens"))
              and a["prompt_tokens"]+a["completion_tokens"] == a["total_tokens"] > 0,
              "Incorrect usage")
        cost = Decimal(10*a["prompt_tokens"]+30*a["completion_tokens"])/1000000
        check(cost == Decimal(a["actual_inr"]), "Incorrect simulated cost")
        total += a["total_tokens"]
        spend += cost
    check(balance["reserved_tokens"] == 0 and Decimal(balance["reserved_inr"]) == 0,
          "Outstanding reservation")
    check(total == balance["used_tokens"] and spend == Decimal(balance["spent_inr"]),
          "Team totals do not agree")


def measure(gateway, admin, base, key):
    gateway.headers["Authorization"] = "Bearer "+key["api_key"]
    samples = [invoke(gateway,i) for i in range(2)]
    for concurrency in (1,4):
        start = len(samples)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            begin = time.perf_counter()
            rows = list(pool.map(lambda i: invoke(gateway,i), range(start,start+SAMPLES)))
            elapsed = time.perf_counter()-begin
        values = describe([r[2] for r in rows],elapsed)
        print(f"clients={concurrency} n={SAMPLES} " +
              "p50={p50:.1f}ms p95={p95:.1f}ms max={maximum:.1f}ms requests/s={rps:.2f}".format(**values))
        samples.extend(rows)
    end = time.monotonic()+20
    while True:
        traces = request(gateway,"GET","/v1/traces?limit=100")["items"]
        if len(traces)>=len(samples) or time.monotonic()>=end:
            break
        time.sleep(0.5)
    attempts = request(admin,"GET",base+"/budget/reservations?limit=100")["items"]
    balance = request(admin,"GET",base+"/budget")
    reconcile(samples,attempts,traces,balance,key["key"]["id"])
    print(f"{len(samples)} matched traces and settlements including two warmups. No holds.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-mock",action="store_true",required=True)
    parser.parse_args()
    teams = "/api/admin/teams"
    with server("backend.gateway.main:app","/ready") as (gateway,_), \
            server("backend.control_plane.main:app",teams+"?limit=1",secrets.token_hex(32)) as (admin,_):
        team = request(admin,"POST",teams,201,dict(name="bench-"+secrets.token_hex(6),
                       rpm=180,token_budget=100000,budget_inr="10"))
        base = teams+"/"+team["id"]
        print("Synthetic team",team["id"],flush=True)
        try:
            key = request(admin,"POST",base+"/keys",201,{"name":"Local benchmark"})
            try:
                measure(gateway,admin,base,key)
            finally:
                revoked = request(admin,"POST",base+"/keys/"+key["key"]["id"]+"/revoke")
                check(revoked["is_active"] is False,"Key revocation failed")
                print("Temporary key revoked")
        finally:
            suspended = request(admin,"POST",base+"/suspend")
            check(suspended["is_active"] is False,"Team suspension failed")
            print("Synthetic team suspended")
    print("PASS local mock benchmark")


if __name__ == "__main__":
    try:
        main()
    except CheckError as exc:
        raise SystemExit(f"FAIL {exc}") from None
    except Exception as exc:
        raise SystemExit(f"FAIL {type(exc).__name__}") from None
