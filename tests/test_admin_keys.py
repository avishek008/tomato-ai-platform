from uuid import UUID
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.shared.models import APIKey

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


async def issue(admin, url):
    r = await admin.post(url + "/keys", json={"name": "App"})
    assert r.status_code == 201
    assert "no-store" in r.headers["cache-control"]
    return r.json()


async def authenticate(db, raw):
    from fastapi.security import HTTPAuthorizationCredentials
    from backend.gateway.auth import get_current_tenant
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint",
                            expire_on_commit=False) as session:
        return await get_current_tenant(
            credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw),
            session=session)


async def test_create(admin, team_url, db_connection):
    from backend.shared.security import hash_api_key
    item = await issue(admin, team_url)
    key, raw = item["key"], item["api_key"]
    assert raw.startswith("tm_") and raw.startswith(key["key_prefix"])
    assert "key_hash" not in key
    tenant = await authenticate(db_connection, raw)
    assert tenant.api_key_id == UUID(key["id"])
    digest = await db_connection.scalar(select(APIKey.key_hash).where(APIKey.id == tenant.api_key_id))
    assert digest == hash_api_key(raw)
    r = await admin.get(team_url+"/keys")
    assert raw not in r.text and digest not in r.text and r.json()["items"] == [key]


async def test_rotate(admin, team_url, db_connection):
    from fastapi import HTTPException
    item = await issue(admin, team_url)
    path = team_url+"/keys/"+item["key"]["id"]+"/rotate"
    r = await admin.post(path)
    assert r.status_code == 201 and "no-store" in r.headers["cache-control"]
    new = r.json()
    assert item["key"]["id"] != new["key"]["id"]
    assert new["key"]["name"] == "App"
    assert (await admin.post(path)).status_code == 409
    with pytest.raises(HTTPException) as exc:
        await authenticate(db_connection, item["api_key"])
    assert exc.value.status_code == 401
    assert (await authenticate(db_connection, new["api_key"])).api_key_id == UUID(new["key"]["id"])
    assert len((await admin.get(team_url+"/keys")).json()["items"]) == 2


async def test_rotation_rollback(admin, team_url, db_connection, monkeypatch):
    from backend.control_plane import keys
    old = await issue(admin, team_url)
    monkeypatch.setattr(keys, "generate_api_key", lambda: old["api_key"])
    r = await admin.post(team_url+"/keys/"+old["key"]["id"]+"/rotate")
    assert r.status_code == 503 and old["api_key"] not in r.text
    assert (await authenticate(db_connection, old["api_key"])).api_key_id == UUID(old["key"]["id"])


async def test_revoke(admin, team_url, db_connection):
    from fastapi import HTTPException
    item = await issue(admin, team_url)
    path = team_url+"/keys/"+item["key"]["id"]
    for _ in range(2):
        r = await admin.post(path+"/revoke")
        assert r.status_code == 200 and r.json()["is_active"] is False
    with pytest.raises(HTTPException) as exc:
        await authenticate(db_connection, item["api_key"])
    assert exc.value.status_code == 401
    assert (await admin.post(path+"/rotate")).status_code == 409


async def test_rename(admin, team_url):
    item = await issue(admin, team_url)
    path = team_url+"/keys/"+item["key"]["id"]
    r = await admin.patch(path, json={"name": "Backend"})
    assert r.json()["name"] == "Backend" and item["api_key"] not in r.text
    assert (await admin.patch(path, json={"name":"X", "is_active":True})).status_code == 422


async def test_cross_team(admin, team_url):
    item = await issue(admin, team_url)
    other = (await admin.post(URL, json={"name":"Other"})).json()["id"]
    path = URL+"/"+other+"/keys/"+item["key"]["id"]
    assert (await admin.patch(path, json={"name":"Other"})).status_code == 404
    for action in ("revoke", "rotate"):
        assert (await admin.post(path+"/"+action)).status_code == 404
    assert (await admin.get(team_url+"/keys")).json()["items"] == [item["key"]]


async def test_suspended(admin, team_url):
    item = await issue(admin, team_url)
    path = team_url+"/keys/"+item["key"]["id"]
    assert (await admin.post(team_url+"/suspend")).status_code == 200
    assert (await admin.post(team_url+"/keys", json={"name":"New"})).status_code == 409
    assert (await admin.post(path+"/rotate")).status_code == 409
    assert (await admin.post(path+"/revoke")).status_code == 200


async def test_team_key_not_admin(admin, team_url):
    item = await issue(admin, team_url)
    admin.headers["Authorization"] = "Bearer "+item["api_key"]
    assert (await admin.get(team_url+"/keys")).status_code == 401
    assert (await admin.post(team_url+"/keys", json={"name":"Bad"})).status_code == 401


async def test_pages(admin, team_url):
    keys = [await issue(admin, team_url) for _ in range(3)]
    path = team_url+"/keys"
    first = (await admin.get(path, params={"limit":2})).json()
    last = (await admin.get(path, params={"limit":2, "cursor":first["next_cursor"]})).json()
    assert last["next_cursor"] is None
    assert [row["id"] for row in first["items"]+last["items"]] == sorted(k["key"]["id"] for k in keys)
    assert (await admin.get(path, params={"active":"false"})).json()["items"] == []


async def test_missing(admin):
    path = URL+"/"+str(uuid4())+"/keys"
    assert (await admin.get(path)).status_code == 404
    assert (await admin.post(path, json={"name":"Missing"})).status_code == 404
