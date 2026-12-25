from uuid import UUID
from uuid import uuid4

import httpx
import pytest
from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.gateway.budgets.service import budget_service
from backend.gateway.routing.metadata import PROVIDER_METADATA

pytestmark = pytest.mark.anyio
URL = "/api/admin/teams"


@pytest.fixture
async def admin(db_connection, monkeypatch):
    token = uuid4().hex + uuid4().hex
    monkeypatch.setenv("TOMATO_ADMIN_TOKEN", token)

    async def session():
        async with AsyncSession(bind=db_connection, join_transaction_mode="create_savepoint",
                                expire_on_commit=False) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test",
                                 headers={"Authorization": "Bearer " + token}) as client:
        yield client


@pytest.fixture
async def team_url(admin):
    r = await admin.post(URL, json={"name": "Before", "rpm": 73, "budget_inr": "10",
                                    "token_budget": 200, "blocked_topics": ["sports"]})
    assert r.status_code == 201
    return URL + "/" + r.json()["id"]



@pytest.fixture
async def ledger(admin, team_url, db_connection):
    team = UUID(team_url.rsplit("/", 1)[1])
    result = await admin.post(team_url+"/keys", json={"name": "Reporting"})
    assert result.status_code == 201
    key = UUID(result.json()["key"]["id"])
    request = uuid4()
    async with AsyncSession(bind=db_connection, join_transaction_mode="create_savepoint",
                            expire_on_commit=False) as db:
        async def reserve(rid, attempt, provider):
            return await budget_service.reserve(
                db, team_id=team, api_key_id=key, request_id=rid, attempt_number=attempt,
                provider=PROVIDER_METADATA[provider], input_tokens=10, max_output_tokens=10)

        first = await reserve(request, 1, "mock-primary")
        await budget_service.release(db, team_id=team, reservation_id=first)
        second = await reserve(request, 2, "mock-primary")
        await budget_service.settle(db, team_id=team, reservation_id=second,
                                    prompt_tokens=10, completion_tokens=5, total_tokens=15)
        third = await reserve(uuid4(), 1, "mock-primary")
        await budget_service.mark_pending_reconciliation(db, team_id=team, reservation_id=third)
        await reserve(uuid4(), 1, "mock-secondary")
    return team_url+"/budget", str(request), str(key)


BASE = "/api/admin/analytics"


@pytest.fixture
async def sample(ledger, db_connection):
    from backend.gateway.tracing.events import RequestTrace
    from backend.gateway.tracing.repository import insert_batch

    url, rid, key = ledger
    team = UUID(url.split("/")[-2])
    common = dict(team_id=team, api_key_id=UUID(key), http_status=200, provider="mock-primary")
    events = (
        RequestTrace(**common, request_id=UUID(rid), duration_ms=100, attempts=2,
                     outcome="success", cache="MISS"),
        RequestTrace(**common, request_id=uuid4(), duration_ms=10, outcome="success", cache="HIT"),
        RequestTrace(**common, request_id=uuid4(), duration_ms=200, outcome="error",
                     streaming=True, cache="BYPASS"),
    )
    assert await insert_batch(db_connection, events) == 3
    return {"team_id": str(team)}


async def test_summary(admin, sample, ledger):
    r = await admin.get(BASE+"/summary", params=sample)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    data = r.json()
    assert data["traced_requests"] == 3 and data["successes"] == 2
    assert data["errors"] == data["streams"] == 1
    assert data["cache_hit_rate"] == 0.5 and data["success_rate"] == pytest.approx(2/3)
    assert data["p50_ms"] == 100 and data["p95_ms"] == pytest.approx(190)
    assert data["settled_attempts"] == 1 and data["used_tokens"] == 15
    actual = (await admin.get(ledger[0])).json()["spent_inr"]
    assert Decimal(data["spent_inr"]) == Decimal(actual) > 0


async def test_missing_trace(admin, ledger, team_url):
    r = await admin.get(BASE+"/summary", params={"team_id": team_url.split("/")[-1]})
    data = r.json()
    assert data["traced_requests"] == 0 and data["p95_ms"] is None
    assert data["settled_attempts"] == 1 and data["used_tokens"] == 15


async def test_providers(admin, sample):
    items = (await admin.get(BASE+"/providers", params=sample)).json()["items"]
    assert len(items) == 1 and items[0]["provider"] == "mock-primary"
    assert items[0]["traced_requests"] == 3 and items[0]["settled_attempts"] == 1


async def test_daily(admin, sample):
    items = (await admin.get(BASE+"/daily", params=sample)).json()["items"]
    assert sum(row["used_tokens"] for row in items) == 15
    assert sum(row["traced_requests"] for row in items) == 3
    assert all(len(row["day"]) == 10 for row in items)


async def test_teams(admin, sample):
    page = (await admin.get(BASE+"/teams", params={**sample, "limit":1})).json()
    assert page["next_cursor"] is None
    assert page["items"][0]["team_id"] == sample["team_id"]


async def test_isolated(admin, sample):
    other = (await admin.post(URL, json={"name":"Other"})).json()["id"]
    r = await admin.get(BASE+"/summary", params={"team_id":other})
    data = r.json()
    assert data["traced_requests"] == data["used_tokens"] == 0
    assert data["cache_hit_rate"] is None and data["success_rate"] is None


async def test_old_window(admin, sample):
    params = dict(sample, start="2001-01-01T00:00:00Z", end="2001-01-02T00:00:00Z")
    data = (await admin.get(BASE+"/summary", params=params)).json()
    assert data["traced_requests"] == data["settled_attempts"] == 0


async def test_invalid(admin):
    assert (await admin.get(BASE+"/summary", params={"team_id":str(uuid4())})).status_code == 404
    assert (await admin.get(BASE+"/teams", params={"limit":101})).status_code == 422
    assert (await admin.get(BASE+"/daily", params={"start":"bad"})).status_code == 422


async def test_auth(admin):
    admin.headers.clear()
    for name in ("summary", "providers", "daily", "teams"):
        assert (await admin.get(BASE+"/"+name)).status_code == 401
