from decimal import Decimal
import pytest
from backend.gateway.tracing.api import trace_usage


def test_route_and_partial():
    rows = [
        dict(attempt_number=2, provider="groq", model="a", status="settled",
             total_tokens=116, actual_inr=Decimal("0.002407500000")),
        dict(attempt_number=1, provider="openrouter", model="b",
             status="pending_reconciliation", total_tokens=None, actual_inr=None)]
    data = trace_usage({"attempts": 2}, rows)
    assert [a["provider"] for a in data["route"]] == ["openrouter", "groq"]
    assert data["accounting"] == "partial" and data["settled_tokens"] == 116
    assert Decimal(data["settled_inr"]) == Decimal("0.0024075")
    rows[1]["status"] = "released"
    assert trace_usage({"attempts": 2}, rows)["accounting"] == "complete"
    rows[1].update(status="settled", total_tokens=5, actual_inr="0.000000000001")
    total = trace_usage({"attempts": 2}, rows)
    assert total["settled_tokens"] == 121 and total["settled_inr"] == "0.002407500001"


def test_unknown_and_cache():
    assert trace_usage({"attempts": 1, "cache": "BYPASS"}, [])["settled_inr"] is None
    assert trace_usage({"attempts": 0, "cache": "HIT"}, [])["settled_tokens"] == 0


@pytest.mark.anyio
async def test_synthetic_guardrail_boundary(authenticated_client, caplog):
    values = ["demo@example.org", "9876543210", "2345 6789 1234", "ABCDE1234F"]
    r = await authenticated_client.post("/v1/chat/completions", json={
        "model": "auto", "messages": [{"role": "user", "content": " | ".join(values)}]})
    assert r.status_code == 200
    answer = r.json()["choices"][0]["message"]["content"]
    for value in values:
        assert value not in answer and value not in caplog.text
    for label in ("PHONE", "EMAIL", "AADHAAR", "PAN"):
        assert "[REDACTED_" + label + "]" in answer


@pytest.mark.anyio
async def test_scoped_ledger_lookup(monkeypatch):
    import sqlite3
    from uuid import uuid4
    import backend.gateway.tracing.api as api

    rid = uuid4()
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        db.execute("""CREATE TABLE budget_reservations (
            team_id TEXT, api_key_id TEXT, request_id TEXT, attempt_number INT,
            provider TEXT, model TEXT, status TEXT, total_tokens INT, actual_inr TEXT)""")
        for team, key, provider in [("same", "mine", "included"),
                                    ("other", "mine", "wrong-team"),
                                    ("same", "other", "wrong-key")]:
            db.execute("INSERT INTO budget_reservations VALUES (?,?,?,?,?,?,?,?,?)",
                       (team, key, str(rid), 1, provider, "a", "settled", 3, "0.005"))

        async def read(conn, sql, args):
            if "gateway_traces" in sql:
                return [{"attempts": 1, "cache": "MISS"}]
            return [dict(r) for r in conn.execute(sql, dict(args, rid=str(args["rid"])))]

        monkeypatch.setattr(api, "read", read)
        result = await api.trace_detail(rid, dict(team="same", key="mine"), db)
        assert [a["provider"] for a in result["route"]] == ["included"]
        assert result["settled_tokens"] == 3 and result["settled_inr"] == "0.005"
    finally:
        db.close()
