from decimal import Decimal
from uuid import UUID
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.shared.models import APIKey, TeamBudgetUsage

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


async def test_partial(admin, team_url):
    r = await admin.patch(team_url, json={"name": " After ", "routing_policy": "fastest",
                                          "blocked_topics": []})
    assert r.status_code == 200
    row = r.json()
    assert row["name"] == "After" and row["routing_policy"] == "fastest"
    assert row["blocked_topics"] == [] and row["rpm"] == 73 and row["token_budget"] == 200
    assert (await admin.get(team_url)).json() == row


async def test_zero(admin, team_url):
    r = await admin.patch(team_url, json={"budget_inr": "0", "rpm": 0, "token_budget": 0})
    assert r.status_code == 200
    assert r.json()["rpm"] == r.json()["token_budget"] == 0


@pytest.mark.parametrize("change,code", [
    ({"budget_inr": "3.000000"}, "inr_below_committed"),
    ({"token_budget": 99}, "tokens_below_committed"),
])
async def test_floor_and_rollback(admin, team_url, db_connection, change, code):
    team_id = UUID(team_url.split("/")[-1])
    await db_connection.execute(update(TeamBudgetUsage).where(
        TeamBudgetUsage.team_id == team_id
    ).values(spent_inr=Decimal("2.000000000001"), reserved_inr=Decimal("1.000000000000"),
             used_tokens=60, reserved_tokens=40))
    before = (await admin.get(team_url)).json()
    r = await admin.patch(team_url, json={"name": "Should roll back", **change})
    assert r.status_code == 409 and r.json()["detail"]["code"] == code
    assert (await admin.get(team_url)).json() == before
    ok = await admin.patch(team_url, json={"budget_inr": "3.000001", "token_budget": 100})
    assert ok.status_code == 200


async def test_invalid(admin, team_url):
    for data in ({}, {"name": None}, {"is_active": False}, {"rpm": -1}):
        assert (await admin.patch(team_url, json=data)).status_code == 422


async def test_missing(admin):
    url = URL + "/" + str(uuid4())
    assert (await admin.patch(url, json={"rpm": 1})).status_code == 404
    assert (await admin.post(url+"/suspend")).status_code == 404
    assert (await admin.post(url+"/activate")).status_code == 404


async def test_auth(admin, team_url):
    admin.headers.clear()
    assert (await admin.patch(team_url, json={"rpm": 2})).status_code == 401
    assert (await admin.post(team_url+"/suspend")).status_code == 401
    assert (await admin.post(team_url+"/activate")).status_code == 401


async def test_activation_and_gateway_auth(admin, team_url, db_connection):
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    from backend.gateway.auth import get_current_tenant
    from backend.shared.security import generate_api_key, get_api_key_prefix, hash_api_key

    team_id = UUID(team_url.split("/")[-1])
    raw = generate_api_key()
    await db_connection.execute(insert(APIKey).values(
        team_id=team_id, name="Temporary", key_prefix=get_api_key_prefix(raw),
        key_hash=hash_api_key(raw), is_active=True))
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw)

    async def authenticate():
        async with AsyncSession(bind=db_connection, join_transaction_mode="create_savepoint",
                                expire_on_commit=False) as session:
            return await get_current_tenant(credentials=credentials, session=session)

    assert (await authenticate()).team_id == team_id
    for _ in range(2):
        r = await admin.post(team_url+"/suspend")
        assert r.status_code == 200 and r.json()["is_active"] is False
    with pytest.raises(HTTPException) as exc:
        await authenticate()
    assert exc.value.status_code == 403
    for _ in range(2):
        r = await admin.post(team_url+"/activate")
        assert r.status_code == 200 and r.json()["is_active"] is True
    assert (await authenticate()).team_id == team_id
