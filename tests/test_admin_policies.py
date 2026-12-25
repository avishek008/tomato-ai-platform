from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db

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



@pytest.fixture(autouse=True)
def mock_config(monkeypatch):
    from backend.control_plane import policies
    from types import SimpleNamespace
    monkeypatch.setattr(policies, "get_settings", lambda: SimpleNamespace(provider_mode="mock"))


async def test_read(admin, team_url):
    r = await admin.get(team_url+"/policy")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["routing_policy"] == "cheapest" and r.json()["blocked_topics"] == ["sports"]


async def test_preview_only(admin, team_url):
    r = await admin.post(team_url+"/policy/preview",
                         json={"text":"sports","routing_policy":"fastest","blocked_topics":[]})
    assert r.status_code == 200
    assert r.json()["providers"][0]["provider"] == "mock-secondary"
    current = (await admin.get(team_url+"/policy")).json()
    assert current["routing_policy"] == "cheapest" and current["blocked_topics"] == ["sports"]


async def test_blocked(admin, team_url):
    r = await admin.post(team_url+"/policy/preview", json={"text":"ＳＰＯＲＴＳ news"})
    assert r.json()["decision"] == "blocked_topic" and not r.json()["providers"]


async def test_redaction(admin, team_url):
    r = await admin.post(team_url+"/policy/preview", json={"text":"Contact demo@example.org"})
    assert r.status_code == 200 and r.json()["redactions"] == 1
    assert "demo@example.org" not in r.text and "Contact" not in r.text


async def test_save(admin, team_url):
    payload = {"routing_policy":"best_quality", "blocked_topics":["order status"]}
    assert (await admin.patch(team_url, json=payload)).status_code == 200
    r = await admin.post(team_url+"/policy/preview", json={"text":"order_status"})
    assert r.json()["decision"] == "blocked_topic" and r.json()["routing_policy"] == "best_quality"
    bad = {"blocked_topics":["order status", "order-status"]}
    assert (await admin.patch(team_url, json=bad)).status_code == 422


async def test_suspended(admin, team_url):
    assert (await admin.post(team_url+"/suspend")).status_code == 200
    r = await admin.post(team_url+"/policy/preview", json={"text":"hello"})
    assert r.json()["decision"] == "team_suspended" and not r.json()["providers"]


async def test_missing(admin):
    path = URL+"/"+str(uuid4())+"/policy"
    assert (await admin.get(path)).status_code == 404
    assert (await admin.post(path+"/preview", json={"text":"hello"})).status_code == 404


async def test_auth(admin, team_url):
    admin.headers.clear()
    assert (await admin.get(team_url+"/policy")).status_code == 401
    assert (await admin.post(team_url+"/policy/preview", json={"text":"hello"})).status_code == 401
