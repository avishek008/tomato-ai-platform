from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.evaluations import jobs, worker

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


@pytest.fixture
def sessions(db_connection):
    return async_sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint",
                              expire_on_commit=False)


@pytest.fixture
def submission(prompt):
    return {"prompt_id": prompt.split("/")[-1], "plan": {
        "versions": [1], "models": ["mock-model"], "max_tokens": 64,
        "cases": [{"key": "delivery", "values": {"order": "ORD-1001"},
                   "expected": "Mock response: Second ORD-1001"}]}}


@pytest.fixture
async def job(admin, team_url, submission):
    base = team_url + "/evaluations"
    r = await admin.post(base, json=submission)
    assert r.status_code == 202, r.text
    return base + "/" + r.json()["id"]


async def test_auth_first(admin, team_url):
    admin.headers.pop("Authorization")
    url = team_url + "/evaluations"
    assert (await admin.post(url, content=b"{")).status_code == 401
    assert (await admin.get(url)).status_code == 401


async def test_detail(admin, job):
    r = await admin.get(job)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    data = r.json()
    assert data["status"] == "queued" and data["planned_calls"] == data["case_count"] == 1
    assert data["models"] == ["mock-model"] and data["versions"] == [1]
    assert "ORD-1001" not in r.text and "expected" not in r.text


async def test_pagination(admin, job, submission):
    base = job.rsplit("/", 1)[0]
    other = await admin.post(base, json=submission)
    assert other.status_code == 202
    first = (await admin.get(base, params={"limit": 1})).json()
    assert first["next_cursor"] == first["items"][0]["id"]
    second = (await admin.get(base, params={"cursor": first["next_cursor"]})).json()
    assert second["next_cursor"] is None
    assert {r["id"] for r in first["items"] + second["items"]} == {
        job.split("/")[-1], other.json()["id"]}


async def test_filters(admin, job, submission):
    base = job.rsplit("/", 1)[0]
    r = await admin.get(base, params={"prompt_id": submission["prompt_id"], "status": "queued"})
    assert len(r.json()["items"]) == 1 and "ORD-1001" not in r.text
    for params in ({"prompt_id": str(uuid4())}, {"status": "failed"}):
        assert not (await admin.get(base, params=params)).json()["items"]
    for params in ({"limit": 0}, {"status": "other"}, {"cursor": str(uuid4())}):
        assert (await admin.get(base, params=params)).status_code == 422


async def test_queued_cancel(admin, job):
    for _ in range(2):
        r = await admin.post(job + "/cancel")
        assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await admin.get(job + "/results")).status_code == 409


async def test_running_cancel(admin, team_url, job, sessions):
    async with sessions.begin() as db:
        assert await jobs.claim(db, team_id=UUID(team_url.split("/")[-1]))
    assert (await admin.get(job)).json()["status"] == "running"
    assert (await admin.post(job + "/cancel")).json()["status"] == "cancelled"


async def test_not_ready(admin, job):
    r = await admin.get(job + "/results")
    assert r.status_code == 409 and r.json()["detail"]["status"] == "queued"


async def test_foreign_team(admin, job, submission):
    other = (await admin.post(URL, json={"name": "Other"})).json()["id"]
    base = URL + "/" + other + "/evaluations"
    foreign = base + "/" + job.split("/")[-1]
    assert not (await admin.get(base)).json()["items"]
    assert (await admin.post(base, json=submission)).status_code == 404
    assert (await admin.get(foreign)).status_code == 404
    assert (await admin.post(foreign + "/cancel")).status_code == 404
    assert (await admin.get(foreign + "/results")).status_code == 404
    assert (await admin.get(job)).json()["status"] == "queued"


@pytest.mark.parametrize("patch", [
    {"versions": [99]}, {"models": ["auto"]}, {"versions": [1, 1]},
    {"cases": [{"key": "x", "values": {"wrong": "private"}, "expected": "answer"}]},
])
async def test_invalid_plan(admin, team_url, submission, patch):
    base = team_url + "/evaluations"
    submission["plan"].update(patch)
    r = await admin.post(base, json=submission)
    assert r.status_code == 422 and "private" not in r.text and "ORD-1001" not in r.text
    assert not (await admin.get(base)).json()["items"]


async def test_unknown_team(admin):
    assert (await admin.get(URL + "/" + str(uuid4()) + "/evaluations")).status_code == 404


async def test_completed_matrix(admin, team_url, prompt, submission, gateway, sessions):
    assert (await admin.post(prompt + "/versions", json=SECOND)).status_code == 201
    submission["plan"]["versions"] = [1, 2]
    base = team_url + "/evaluations"
    submitted = await admin.post(base, json=submission)
    assert submitted.status_code == 202 and submitted.json()["planned_calls"] == 2
    job = base + "/" + submitted.json()["id"]
    key = gateway.headers["Authorization"].split()[1]
    assert await worker.process_one(sessions, gateway, key) == "completed"
    assert (await admin.get(job)).json()["status"] == "completed"
    result = await admin.get(job + "/results")
    assert result.status_code == 200 and "ORD-1001" not in result.text
    data = result.json()
    assert [s["accuracy"] for s in data["summary"]] == [0, 1]
    assert [r["outcome"] for r in data["items"]] == ["mismatch", "pass"]
    assert all(r["request_id"] for r in data["items"])
    assert (await admin.post(job + "/cancel")).status_code == 409
