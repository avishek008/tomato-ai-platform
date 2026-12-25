from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.shared.models import APIKey, Team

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


async def test_create_and_read(admin):
    data = dict(name="Sales", rpm=42, token_budget=12000, budget_inr="112.25",
                routing_policy="fastest", blocked_topics=["sports"])
    r = await admin.post(URL, json=data)
    assert r.status_code == 201
    row = r.json()
    assert row["is_active"] and Decimal(row["budget_inr"]) == Decimal("112.25")
    for key in ("name", "rpm", "token_budget", "routing_policy", "blocked_topics"):
        assert row[key] == data[key]
    assert (await admin.get(URL + "/" + row["id"])).json() == row
    assert not ({"api_keys", "api_key", "key_prefix", "key_hash"} & row.keys())


async def test_no_auto_key(admin, db_connection):
    before = await db_connection.scalar(select(func.count()).select_from(APIKey))
    r = await admin.post(URL, json={"name": "Zero budget", "rpm": 0, "budget_inr": 0,
                                    "token_budget": 0})
    assert r.status_code == 201
    assert await db_connection.scalar(select(func.count()).select_from(APIKey)) == before


async def test_no_auth_no_write(admin, db_connection):
    before = await db_connection.scalar(select(func.count()).select_from(Team))
    admin.headers.clear()
    assert (await admin.post(URL, json={"name": "no"})).status_code == 401
    assert await db_connection.scalar(select(func.count()).select_from(Team)) == before


async def test_pagination(admin):
    for _ in range(3):
        assert (await admin.post(URL, json={"name": "Demo-" + uuid4().hex})).status_code == 201
    first = (await admin.get(URL, params={"limit": 2, "active": "true"})).json()
    assert len(first["items"]) == 2 and first["next_cursor"] == first["items"][-1]["id"]
    second = (await admin.get(URL, params={"limit": 2, "active": "true",
                                           "cursor": first["next_cursor"]})).json()
    assert second["items"][0]["id"] > first["next_cursor"]
    assert all(row["is_active"] for row in first["items"] + second["items"])


async def test_invalid(admin):
    r = await admin.post(URL, json={"name": "Demo", "api_key": "do-not-echo"})
    assert r.status_code == 422 and "do-not-echo" not in r.text
    assert (await admin.get(URL, params={"limit": 101})).status_code == 422
    assert (await admin.get(URL, params={"cursor": "bad"})).status_code == 422


async def test_absent(admin):
    assert (await admin.get(f"{URL}/{uuid4()}")).status_code == 404


async def test_routes_separate(admin):
    assert (await admin.post("/api/eval/team")).status_code == 404
    assert (await admin.post("/v1/chat/completions")).status_code == 404
