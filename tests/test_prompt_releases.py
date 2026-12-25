from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.shared.models import BudgetReservation

pytestmark = pytest.mark.anyio
URL = "/api/admin/teams"
RUN = "/v1/prompts/refund/chat/completions"
PAYLOAD = {"values": {"order": "ORD-1001"}}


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
                                    "token_budget": 10000, "blocked_topics": ["sports"]})
    assert r.status_code == 201
    return URL + "/" + r.json()["id"]



@pytest.fixture
async def prompt(admin, team_url):
    base = team_url + "/prompts"
    response = await admin.post(base, json=FIRST)
    assert response.status_code == 201, response.text
    return base + "/" + response.json()["id"]


FIRST = {"slug": "refund", "user_template": "First {{order}}"}
SECOND = {"expected_latest": 1, "user_template": "Second {{order}}"}


@pytest.fixture
async def gateway(admin, team_url, eval_client):
    r = await admin.post(team_url + "/keys", json={"name": "Prompt test"})
    assert r.status_code == 201
    eval_client.headers["Authorization"] = "Bearer " + r.json()["api_key"]
    return eval_client


async def release(admin, prompt, target=1, previous=None, status=200):
    r = await admin.put(prompt + "/release", json={"version": target, "expected_active": previous})
    assert r.status_code == status, r.text
    if status == 200:
        assert r.json()["active_version"] == target
        assert (await admin.get(prompt)).json()["active_version"] == target


async def test_release_auth(admin, prompt):
    admin.headers.pop("Authorization")
    await release(admin, prompt, status=401)


async def test_release_validation(admin, prompt):
    for data in ({"version": 1}, {"expected_active": None, "version": True},
                 {"version": 0, "expected_active": None}):
        assert (await admin.put(prompt + "/release", json=data)).status_code == 422
    await release(admin, prompt, target=2, status=404)


async def test_release_conflicts(admin, prompt):
    await release(admin, prompt, previous=1, status=409)
    await release(admin, prompt)
    await release(admin, prompt, status=409)
    await release(admin, prompt, previous=2, status=409)
    assert (await admin.get(prompt)).json()["active_version"] == 1


async def test_unpublished(gateway, prompt):
    r = await gateway.post(RUN, json=PAYLOAD)
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "published_prompt_not_found"


async def test_requires_team_key(eval_client):
    assert (await eval_client.post(RUN, json=PAYLOAD)).status_code == 401


@pytest.mark.parametrize("stream", [False, True])
async def test_inference(admin, prompt, gateway, db_connection, stream):
    await release(admin, prompt)
    r = await gateway.post(RUN, json=dict(PAYLOAD, stream=stream))
    assert r.status_code == 200, r.text
    assert r.headers["X-Tomato-Prompt-Version"] == "1"
    assert r.headers["X-Tomato-Cache"] == "BYPASS"
    assert "ORD-1001" in r.text
    if stream:
        assert "[DONE]" in r.text
    else:
        assert "First ORD-1001" in r.json()["choices"][0]["message"]["content"]
    rows = (await db_connection.execute(select(BudgetReservation.status,
            BudgetReservation.total_tokens).where(
                BudgetReservation.request_id == UUID(r.headers["X-Tomato-Request-ID"])))).all()
    assert len(rows) == 1 and rows[0].status == "settled" and rows[0].total_tokens > 0


async def test_rollback(admin, prompt, gateway):
    await release(admin, prompt)
    assert (await admin.post(prompt + "/versions", json=SECOND)).status_code == 201
    for previous, active, expected in ((None, 1, "First"), (1, 2, "Second"), (2, 1, "First")):
        if previous is not None:
            await release(admin, prompt, active, previous)
        r = await gateway.post(RUN, json=PAYLOAD)
        assert r.headers["X-Tomato-Prompt-Version"] == str(active)
        assert expected + " ORD-1001" in r.text
    assert (await admin.get(prompt)).json()["latest_version"] == 2


async def test_guardrails(admin, prompt, gateway):
    await release(admin, prompt)
    r = await gateway.post(RUN, json={"values": {"order": "demo@example.org"}})
    assert r.status_code == 200
    assert "demo@example.org" not in r.text and "[REDACTED_EMAIL]" in r.text
    r = await gateway.post(RUN, json={"values": {"order": "sports"}})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "blocked_topic"


async def test_invalid_inputs(admin, prompt, gateway):
    await release(admin, prompt)
    for data in ({}, dict(PAYLOAD, version=1), dict(PAYLOAD, messages=[]),
                 {"values": {"order": "hello", "extra": "private"}}):
        r = await gateway.post(RUN, json=data)
        assert r.status_code == 422
        if "extra" in data.get("values", {}):
            assert "private" not in r.text


async def test_tenant_boundary(admin, prompt, gateway):
    await release(admin, prompt)
    other = await admin.post(URL, json={"name": "Other"})
    team = URL + "/" + other.json()["id"]
    await release(admin, team + "/prompts/" + prompt.split("/")[-1], status=404)
    key = await admin.post(team + "/keys", json={"name": "Other key"})
    r = await gateway.post(RUN, json=PAYLOAD,
                           headers={"Authorization": "Bearer " + key.json()["api_key"]})
    assert r.status_code == 404
