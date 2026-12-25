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


async def test_empty(admin, team_url):
    url = team_url+"/budget"
    row = (await admin.get(url)).json()
    assert Decimal(row["remaining_inr"]) == 10 and row["remaining_tokens"] == 200
    assert (await admin.get(url+"/providers")).json() == []
    assert (await admin.get(url+"/reservations")).json() == {"items": [], "next_cursor": None}


async def test_totals(admin, ledger):
    url, _, _ = ledger
    response = await admin.get(url)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["used_tokens"] == 15 and data["reserved_tokens"] == 40
    assert data["remaining_tokens"] == 145
    providers = (await admin.get(url+"/providers")).json()
    assert Decimal(data["spent_inr"]) == sum(Decimal(p["spent_inr"]) for p in providers) > 0
    assert Decimal(data["reserved_inr"]) == sum(Decimal(p["held_inr"]) for p in providers) > 0
    assert Decimal(data["remaining_inr"]) == 10 - Decimal(data["spent_inr"]) - Decimal(data["reserved_inr"])


async def test_attempts(admin, ledger):
    url, _, _ = ledger
    a, b = (await admin.get(url+"/providers")).json()
    assert a["provider"] == "mock-primary"
    assert a["attempts"] == 3 and a["requests"] == 2
    assert a["settled"] == a["released"] == a["pending"] == 1
    assert a["held_tokens"] == a["pending_tokens"] == 20
    assert Decimal(a["pending_inr"]) == Decimal(a["held_inr"]) > 0
    assert b["reserved"] == 1 and b["pending"] == b["used_tokens"] == 0


async def test_filters(admin, ledger):
    url, request, key = ledger
    path = url+"/reservations"
    r = await admin.get(path, params={"request_id": request, "api_key_id": key})
    assert sorted(row["attempt_number"] for row in r.json()["items"]) == [1, 2]
    assert "key_hash" not in r.text and "key_prefix" not in r.text
    rows = (await admin.get(path, params={"status":"pending_reconciliation",
                                         "provider":"mock-primary"})).json()["items"]
    assert len(rows) == 1 and rows[0]["actual_inr"] is None


async def test_pages(admin, ledger):
    path = ledger[0]+"/reservations"
    a = (await admin.get(path, params={"limit":2})).json()
    b = (await admin.get(path, params={"limit":2, "cursor":a["next_cursor"]})).json()
    assert b["next_cursor"] is None
    assert len({row["id"] for row in a["items"] + b["items"]}) == 4


async def test_isolation(admin, ledger):
    other = (await admin.post(URL, json={"name":"Other"})).json()["id"]
    target = URL+"/"+other+"/budget/reservations"
    r = await admin.get(target, params={"request_id":ledger[1]})
    assert r.json()["items"] == []
    src = (await admin.get(ledger[0]+"/reservations", params={"limit":1})).json()
    assert (await admin.get(target, params={"cursor":src["next_cursor"]})).status_code == 422


async def test_invalid(admin, team_url):
    for params in ({"limit":101}, {"status":"unknown"}, {"cursor":"invalid"}):
        assert (await admin.get(team_url+"/budget/reservations", params=params)).status_code == 422


async def test_unauthorized(admin, team_url):
    admin.headers.clear()
    for suffix in ("", "/providers", "/reservations"):
        assert (await admin.get(team_url+"/budget"+suffix)).status_code == 401


async def test_unknown(admin):
    path = URL+"/"+str(uuid4())+"/budget"
    for suffix in ("", "/providers", "/reservations"):
        assert (await admin.get(path+suffix)).status_code == 404
