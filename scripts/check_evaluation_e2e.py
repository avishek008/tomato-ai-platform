"""Ubuntu local smoke test. Creates a synthetic team in the configured development DB."""
import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from decimal import Decimal
from uuid import UUID

import httpx


class CheckError(Exception):
    pass


def check(ok, message):
    if not ok:
        raise CheckError(message)


def verify(results, attempts, balance, traces, key_id):
    expected = {(v, k): ("pass" if v == 2 else "mismatch")
                for v in (1, 2) for k in ("first", "second")}
    rows = results["items"]
    check(len(rows) == 4 and {(r["version"], r["case_key"]): r["outcome"] for r in rows}
          == expected, "Unexpected case outcomes")
    check(all(r["model"] == "mock-model" for r in rows), "Unexpected model")
    ids = {str(UUID(r["request_id"])) for r in rows}
    check(len(ids) == 4, "Repeated gateway request ID")
    summary = results["summary"]
    check(len(summary) == 2 and {s["version"] for s in summary} == {1, 2}, "Missing summary")
    for s in summary:
        passed = 2 if s["version"] == 2 else 0
        check((s["model"], s["total"], s["passed"], s["errors"], s["mismatches"], s["accuracy"])
              == ("mock-model", 2, passed, 0, 2-passed, passed / 2), "Incorrect summary")
    check(len(attempts) == 4 and {r["request_id"] for r in attempts} == ids, "Billing ID mismatch")
    for a in attempts:
        check(a["status"] == "settled" and a["attempt_number"] == 1 and a["api_key_id"] == key_id
              and a["provider"] == "mock-primary" and a["model"] == "mock-model", "Unexpected billing attempt")
        check(a["total_tokens"] == a["prompt_tokens"] + a["completion_tokens"] > 0,
              "Token mismatch")
        cost = Decimal(10*a["prompt_tokens"] + 30*a["completion_tokens"]) / 1000000
        check(Decimal(a["actual_inr"]) == cost, "Mock pricing mismatch")
    check(balance["reserved_tokens"] == 0 and Decimal(balance["reserved_inr"]) == 0, "Unsettled hold")
    check(balance["used_tokens"] == sum(a["total_tokens"] for a in attempts)
          and Decimal(balance["spent_inr"]) == sum(Decimal(a["actual_inr"]) for a in attempts),
          "Team balance mismatch")
    check(len(traces) == 4 and {r["request_id"] for r in traces} == ids, "Trace ID mismatch")
    for t in traces:
        check(t["outcome"] == "success" and t["http_status"] == 200 and not t["fallback"]
              and not t["streaming"] and t["attempts"] == 1 and t["cache"] == "BYPASS"
              and t["provider"] == "mock-primary", "Unexpected trace metadata")


def environment():
    env = dict(os.environ, PROVIDER_MODE="mock", EVAL_ENABLED="false",
               CACHE_ENABLED="false", HF_HUB_OFFLINE="1", WEB_CONCURRENCY="1")
    for name in ("TOMATO_EVAL_TEAM_KEY", "TOMATO_ADMIN_TOKEN"):
        env.pop(name, None)
    return env


@contextmanager
def server(module, probe, token=None):
    env = environment()
    headers = {}
    if token:
        env["TOMATO_ADMIN_TOKEN"] = token
        headers["Authorization"] = "Bearer " + token
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        fd = sock.fileno()
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", module, "--fd", str(fd),
                                 "--workers", "1", "--no-access-log", "--log-level", "warning"],
                                pass_fds=(fd,), env=env)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                              timeout=10, headers=headers) as client:
                end = time.monotonic() + 60
                while time.monotonic() < end:
                    check(proc.poll() is None, f"{module} stopped during startup")
                    try:
                        if client.get(probe, timeout=2).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.25)
                else:
                    raise CheckError(f"{module} did not become ready")
                print("Ready", module, port, flush=True)
                yield client, port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def request(client, method, path, status=200, data=None):
    r = client.request(method, path, json=data)
    check(r.status_code == status, f"{method} {path} returned HTTP {r.status_code}, expected {status}")
    return r.json()


def exercise(admin, gateway, port, base, key):
    prompt = base + "/prompts"
    pid = request(admin, "POST", prompt, 201,
                  {"slug": "orders", "user_template": "First {{order}}"})["id"]
    request(admin, "POST", prompt + "/" + pid + "/versions", 201,
            {"expected_latest": 1, "user_template": "Second {{order}}"})
    cases = [{"key": k, "values": {"order": value}, "expected": "Mock response: Second " + value}
             for k, value in (("first", "ORD-1001"), ("second", "ORD-1002"))]
    payload = {"prompt_id": pid, "plan": {"versions": [1, 2], "models": ["mock-model"],
                                          "max_tokens": 64, "cases": cases}}
    url = base + "/evaluations"
    cancelled = url + "/" + request(admin, "POST", url, 202, payload)["id"]
    check(request(admin, "POST", cancelled + "/cancel")["status"] == "cancelled", "Cancel failed")
    job = request(admin, "POST", url, 202, payload)
    check(job["status"] == "queued" and job["planned_calls"] == 4, "Unexpected job")
    print("Queued", job["id"], flush=True)
    path = url + "/" + job["id"]
    env = environment()
    env["TOMATO_EVAL_TEAM_KEY"] = key["api_key"]
    subprocess.run([sys.executable, "-m", "scripts.run_evaluation_worker", "--once",
                    "--port", str(port)], env=env, timeout=150, check=True)
    check(request(admin, "GET", path)["status"] == "completed", "Job did not complete")
    check(request(admin, "GET", cancelled)["status"] == "cancelled", "Cancelled job changed")
    results = request(admin, "GET", path + "/results")
    check(results["job_id"] == job["id"], "Wrong job ID")
    attempts = request(admin, "GET", base + "/budget/reservations")["items"]
    balance = request(admin, "GET", base + "/budget")
    gateway.headers["Authorization"] = "Bearer " + key["api_key"]
    end = time.monotonic() + 20
    while True:
        traces = request(gateway, "GET", "/v1/traces")["items"]
        if len(traces) >= 4 or time.monotonic() >= end:
            break
        time.sleep(0.5)
    verify(results, attempts, balance, traces, key["key"]["id"])
    print("V1 0/2, V2 2/2. Four matching request IDs, settlements and traces.")
    print("Mock tokens", balance["used_tokens"], "simulated INR", balance["spent_inr"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-mock", action="store_true", required=True)
    parser.parse_args()
    teams = "/api/admin/teams"
    with server("backend.gateway.main:app", "/ready") as (gateway, port), \
            server("backend.control_plane.main:app", teams + "?limit=1", secrets.token_hex(32)) as (admin, _):
        team = request(admin, "POST", teams, 201, {"name": "eval-smoke-" + secrets.token_hex(5),
                       "rpm": 120, "token_budget": 10000, "budget_inr": "10"})
        base = teams + "/" + team["id"]
        print("Synthetic team", team["id"], flush=True)
        try:
            key = request(admin, "POST", base + "/keys", 201, {"name": "Temporary evaluation"})
            try:
                exercise(admin, gateway, port, base, key)
            finally:
                revoked = request(admin, "POST", base + "/keys/" + key["key"]["id"] + "/revoke")
                check(revoked["is_active"] is False, "Key revocation failed")
                print("Temporary key revoked")
        finally:
            suspended = request(admin, "POST", base + "/suspend")
            check(suspended["is_active"] is False, "Team suspension failed")
            print("Synthetic team suspended")
    print("PASS evaluation round trip")


if __name__ == "__main__":
    try:
        main()
    except CheckError as exc:
        raise SystemExit(f"FAIL {exc}") from None
    except Exception as exc:
        raise SystemExit(f"FAIL {type(exc).__name__}") from None
