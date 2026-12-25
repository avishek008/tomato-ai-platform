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



@pytest.fixture
async def prompt(admin, team_url):
    base = team_url + "/prompts"
    response = await admin.post(base, json=FIRST)
    assert response.status_code == 201, response.text
    return base + "/" + response.json()["id"]


FIRST = {"slug": "refund", "system_template": "Use {{lang}}", "user_template": "Order {{id}}"}
SECOND = {"expected_latest": 1, "user_template": "Second"}


async def test_auth(admin, team_url):
    admin.headers.pop("Authorization")
    assert (await admin.post(team_url + "/prompts", json=FIRST)).status_code == 401


async def test_creation(admin, team_url):
    r = await admin.post(team_url + "/prompts", json=FIRST)
    assert r.status_code == 201
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["draft"]["variables"] == ["id", "lang"]
    assert r.json()["active_version"] is None


async def test_conflict(admin, team_url, prompt):
    assert (await admin.post(team_url + "/prompts", json=FIRST)).status_code == 409
    assert (await admin.get(prompt)).json()["latest_version"] == 1


async def test_append(admin, prompt):
    r = await admin.post(prompt + "/versions", json=SECOND)
    assert r.status_code == 201 and r.json()["version"] == 2
    assert (await admin.get(prompt + "/versions/1")).json()["user_template"] == FIRST["user_template"]
    info = (await admin.get(prompt)).json()
    assert info["latest_version"] == 2 and info["active_version"] is None


async def test_stale(admin, prompt):
    path = prompt + "/versions"
    assert (await admin.post(path, json=SECOND)).status_code == 201
    assert (await admin.post(path, json=SECOND)).status_code == 409
    assert (await admin.post(path, json=dict(SECOND, expected_latest=5))).status_code == 409
    assert (await admin.get(prompt)).json()["latest_version"] == 2


async def test_history(admin, prompt):
    path = prompt + "/versions"
    assert (await admin.post(path, json=SECOND)).status_code == 201
    page = (await admin.get(path, params={"limit": 1})).json()
    assert page["items"][0]["version"] == page["next_cursor"] == 2
    page = (await admin.get(path, params={"cursor": 2})).json()
    assert [x["version"] for x in page["items"]] == [1]
    assert page["next_cursor"] is None


async def test_pagination(admin, team_url, prompt):
    path = team_url + "/prompts"
    assert (await admin.post(path, json=dict(FIRST, slug="support"))).status_code == 201
    p1 = (await admin.get(path, params={"limit": 1})).json()
    assert p1["next_cursor"] == p1["items"][0]["id"]
    p2 = (await admin.get(path, params={"cursor": p1["next_cursor"]})).json()
    assert p2["next_cursor"] is None
    assert {x["slug"] for x in p1["items"] + p2["items"]} == {"refund", "support"}
    assert "user_template" not in p1["items"][0]


async def test_other_team(admin, prompt):
    r = await admin.post(URL, json={"name": "Another", "rpm": 60, "budget_inr": "10"})
    assert r.status_code == 201
    base = URL + "/" + r.json()["id"] + "/prompts"
    foreign = base + "/" + prompt.rsplit("/", 1)[1]
    assert (await admin.get(base)).json()["items"] == []
    assert (await admin.post(base, json=FIRST)).status_code == 201
    for suffix in ("", "/versions", "/versions/1"):
        assert (await admin.get(foreign + suffix)).status_code == 404
    assert (await admin.post(foreign + "/versions", json=SECOND)).status_code == 404
    assert (await admin.post(foreign + "/versions/1/preview", json={})).status_code == 404


async def test_preview(admin, prompt):
    result = await admin.post(prompt + "/versions/1/preview",
                              json={"values": {"lang": "Hindi", "id": "{{lang}}"}})
    assert result.status_code == 200
    assert result.json()["messages"] == [{"role": "system", "content": "Use Hindi"},
                                         {"role": "user", "content": "Order {{lang}}"}]


async def test_preview_errors(admin, prompt):
    for values in ({"lang": "private"}, {"lang": "private", "id": "x", "extra": "x"}):
        r = await admin.post(prompt + "/versions/1/preview", json={"values": values})
        assert r.status_code == 422 and "private" not in r.text


async def test_validation(admin, team_url):
    base = team_url + "/prompts"
    for patch in ({"user_template": "{{private.x}}"}, {"slug": "Bad Name"}, {"active_version": 1}):
        r = await admin.post(base, json={**FIRST, **patch})
        assert r.status_code == 422 and "private" not in r.text
    assert (await admin.get(base)).json()["items"] == []


async def test_missing(admin, prompt):
    assert (await admin.get(prompt + "/versions/9")).status_code == 404
    assert (await admin.get(prompt + "/versions/0")).status_code == 422
    assert (await admin.post(f"{URL}/{uuid4()}/prompts", json=FIRST)).status_code == 404
