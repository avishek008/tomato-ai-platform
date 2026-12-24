"""Exercise actual team creation and authenticated chat with mock providers."""
import pytest
from sqlalchemy import text
from backend.gateway.budgets.execution import RequestBudget
from backend.gateway.routing.executor import ProviderExecutor
from backend.gateway.streaming.executor import StreamingExecutor

pytestmark = pytest.mark.anyio
CHAT = "/v1/chat/completions"


async def headers(client, topics):
    result = await client.post("/api/eval/team", json={"blocked_topics":topics})
    assert result.status_code == 200
    return {"Authorization": "Bearer " + result.json()["api_key"]}


def payload(content, stream=False):
    return {"model":"auto", "stream":stream, "messages":[{"role":"user", "content":content}]}


@pytest.mark.parametrize("stream", [False, True])
async def test_block_precedes_reservation_and_execution(eval_client, monkeypatch, db_connection, stream):
    auth = await headers(eval_client, ["online gambling"])
    def unexpected(*args, **kwargs):
        pytest.fail("Blocked request reached reservation or inference")
    monkeypatch.setattr(RequestBudget, "reserve", unexpected)
    monkeypatch.setattr(ProviderExecutor, "execute", unexpected)
    monkeypatch.setattr(StreamingExecutor, "execute", unexpected)
    from backend.shared.security import hash_api_key
    sql = text("""
        SELECT count(*) FROM budget_reservations r
        JOIN api_keys k ON r.api_key_id=k.id
        WHERE k.key_hash=:digest
    """)
    args = {"digest": hash_api_key(auth["Authorization"].split()[1])}
    r = await eval_client.post(CHAT, headers=auth, json=payload("Online-GAMBLING demo@example.org", stream))
    assert r.status_code == 403
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["detail"]["code"] == "blocked_topic"
    assert "gambling" not in r.text.lower() and "demo@example.org" not in r.text
    assert await db_connection.scalar(sql, args) == 0


async def test_blocked_for_only_one_team(eval_client):
    a = await headers(eval_client, ["gambling"])
    b = await headers(eval_client, ["politics"])
    for auth, status in [(a,403), (b,200), (a,403)]:
        r = await eval_client.post(CHAT, headers=auth, json=payload("Gambling"))
        assert r.status_code == status


async def test_tool_result_policy(eval_client):
    auth = await headers(eval_client, ["gambling"])
    body = payload("check order")
    body["messages"].extend([
        {"role":"assistant", "content":None, "tool_calls":[{
            "type":"function","id":"call_1","function":{"name":"lookup","arguments":"{}"}}]},
        {"role":"tool","tool_call_id":"call_1","content":r'{"text":"gamb\u006cing"}'},
    ])
    response = await eval_client.post(CHAT, json=body, headers=auth)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "blocked_topic"


async def test_policy_does_not_skip_redaction(eval_client):
    auth = await headers(eval_client, ["art"])
    r = await eval_client.post(CHAT, headers=auth, json=payload("cartoon demo@example.org"))
    assert r.status_code == 200
    assert "[REDACTED_EMAIL]" in r.text
    assert "demo@example.org" not in r.text
