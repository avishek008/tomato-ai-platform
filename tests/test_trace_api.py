from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.tracing.api import router
from backend.gateway.tracing.events import RequestTrace
from backend.gateway.tracing.repository import insert_batch
from backend.shared.database import get_db
from backend.shared.models import Team, APIKey
from backend.shared.security import generate_api_key, hash_api_key, get_api_key_prefix

pytestmark = pytest.mark.anyio
URL = "/v1/traces"


@pytest.fixture
async def api(db_connection, test_redis):
    db = db_connection
    app = FastAPI()
    app.include_router(router)
    app.state.redis = test_redis

    async def session():
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint",
                                expire_on_commit=False) as s:
            yield s

    app.dependency_overrides[get_db] = session
    keys, events = [], []
    now = datetime.now(UTC) - timedelta(seconds=30)
    for i in range(3):
        if i != 1:
            team = await db.scalar(insert(Team).values(
                name=f"trace-{uuid4().hex[:12]}", rpm=60, budget_inr=500,
                routing_policy="cheapest", blocked_topics=[], is_active=True,
            ).returning(Team.id))
        raw = generate_api_key()
        keys.append({"Authorization": "Bearer " + raw})
        key = await db.scalar(insert(APIKey).values(
            team_id=team, name=f"Test {i}", key_prefix=get_api_key_prefix(raw),
            key_hash=hash_api_key(raw), is_active=True,
        ).returning(APIKey.id))
        if i == 0:
            for j, outcome in enumerate(("success", "success", "error", "rejected", "cancelled")):
                events.append(RequestTrace(
                    request_id=uuid4(), team_id=team, api_key_id=key, ended_at=now,
                    outcome=outcome, http_status=403 if j == 3 else 200, duration_ms=10*(j+1),
                    provider="groq" if j < 3 else None, streaming=j == 2,
                    cache=("HIT", "MISS", "BYPASS", None, None)[j], fallback=j == 1,
                ))
    await insert_batch(db, tuple(events))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, keys, events


async def test_auth(api):
    client, _, _ = api
    assert (await client.get(URL)).status_code == 401


@pytest.mark.parametrize("key_index", [1, 2])
async def test_isolation(api, key_index):
    client, keys, events = api
    headers = keys[key_index]
    assert (await client.get(URL, headers=headers)).json()["items"] == []
    summary = (await client.get(URL+"/summary", headers=headers)).json()
    assert summary["total"] == 0 and summary["cache_hit_rate"] is None
    assert summary["p95_ms"] is None
    assert (await client.get(f"{URL}/{events[0].request_id}", headers=headers)).status_code == 404


async def test_detail(api):
    client, keys, events = api
    r = await client.get(f"{URL}/{events[0].request_id}", headers=keys[0])
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    assert r.json()["request_id"] == str(events[0].request_id)
    assert "api_key_id" not in r.json() and "team_id" not in r.json()


async def test_pagination(api):
    client, keys, events = api
    params = {"limit": 2}
    seen = []
    for _ in range(3):
        page = (await client.get(URL, headers=keys[0], params=params)).json()
        seen.extend(item["request_id"] for item in page["items"])
        params["cursor"] = page["next_cursor"]
    assert params["cursor"] is None
    assert seen == sorted([str(e.request_id) for e in events], reverse=True)


async def test_summary(api):
    client, keys, _ = api
    row = (await client.get(URL+"/summary", headers=keys[0])).json()
    assert row["total"] == 5 and row["successes"] == 2
    assert row["errors"] == row["rejected"] == row["cancelled"] == 1
    assert row["fallbacks"] == row["streams"] == 1
    assert row["cache_hit_rate"] == 0.5
    assert row["p50_ms"] == 30 and row["p95_ms"] == pytest.approx(48)


async def test_filters(api):
    client, keys, _ = api
    params = {"provider": "groq", "outcome": "success", "streaming": False, "fallback": False}
    data = (await client.get(URL, headers=keys[0], params=params)).json()
    assert [r["cache"] for r in data["items"]] == ["HIT"]
    stats = (await client.get(URL+"/summary", headers=keys[0], params=params)).json()
    assert stats["total"] == 1 and stats["cache_hit_rate"] == 1


async def test_end_exclusive(api):
    client, keys, events = api
    end = events[0].ended_at.isoformat()
    r = await client.get(URL, headers=keys[0], params={"end": end})
    assert r.json()["items"] == []


@pytest.mark.parametrize("params", [
    {"limit": 101}, {"cursor": "broken"}, {"outcome": "unknown"},
    {"start": "2026-01-01T00:00:00"}, {"team_id": str(uuid4())},
    {"start": "2026-01-01T00:00:00Z", "end": "2026-03-01T00:00:00Z"},
])
async def test_invalid(api, params):
    client, keys, _ = api
    assert (await client.get(URL, headers=keys[0], params=params)).status_code == 422
