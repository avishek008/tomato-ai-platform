from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.evaluations import jobs, worker
from backend.evaluations.runner import Case, Plan

from backend.control_plane.main import app
from backend.shared.database import get_db
from backend.shared.models import BudgetReservation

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
async def queued(admin, prompt, team_url, sessions):
    resp = await admin.post(prompt + "/versions", json=SECOND)
    assert resp.status_code == 201
    tid = UUID(team_url.split("/")[-1])
    plan = Plan(versions=[1, 2], models=["mock-model"], cases=[
        Case(key="delivery", values={"order": "ORD-1001"}, expected="Mock response: Second ORD-1001")])
    async with sessions.begin() as db:
        jid = await jobs.enqueue(db, team_id=tid, prompt_id=UUID(prompt.split("/")[-1]), plan=plan)
    return dict(team_id=tid, job_id=jid)


def key(gateway):
    return gateway.headers["Authorization"].split()[1]


async def test_worker_roundtrip(sessions, queued, gateway):
    assert await worker.process_one(sessions, gateway, key(gateway)) == "completed"
    assert await worker.process_one(sessions, gateway, key(gateway)) == "idle"
    async with sessions.begin() as db:
        rows = await jobs.scores(db, **queued)
        assert [(r.version, r.outcome) for r in rows] == [(1, "mismatch"), (2, "pass")]
        ids = {r.request_id for r in rows}
        assert len(ids) == 2 and None not in ids
        billed = (await db.scalars(select(BudgetReservation.request_id).where(
            BudgetReservation.team_id == queued["team_id"],
            BudgetReservation.request_id.in_(ids), BudgetReservation.status == "settled"))).all()
        assert set(billed) == ids and len(billed) == 2


async def test_wrong_key(sessions, queued, gateway):
    with pytest.raises(worker.WorkerAccessError):
        await worker.process_one(sessions, gateway, "wrong-key")
    async with sessions.begin() as db:
        assert await jobs.state(db, **queued) == "queued"


async def test_team_scope(sessions, queued, gateway, admin):
    other = (await admin.post(URL, json={"name": "Other"})).json()["id"]
    raw = (await admin.post(URL + "/" + other + "/keys", json={"name": "Other"})).json()["api_key"]
    assert await worker.process_one(sessions, gateway, raw) == "idle"
    async with sessions.begin() as db:
        assert await jobs.state(db, **queued) == "queued"


async def test_cancel_between_cases(sessions, queued, gateway, monkeypatch):
    send = worker.invoke
    calls = []

    async def cancel_after(*args, **kwargs):
        calls.append(1)
        result = await send(*args, **kwargs)
        async with sessions.begin() as db:
            await jobs.cancel(db, **queued)
        return result

    monkeypatch.setattr(worker, "invoke", cancel_after)
    assert await worker.process_one(sessions, gateway, key(gateway)) == "stopped"
    assert len(calls) == 1
    async with sessions.begin() as db:
        assert await jobs.state(db, **queued) == "cancelled"
        assert not await jobs.scores(db, **queued)


@pytest.mark.parametrize("mode,model", [("live", "mock-model"), ("mock", "unknown")])
async def test_target_rejected(gateway, mode, model):
    r = await gateway.post("/v1/chat/completions", headers={"X-Tomato-Evaluation": mode},
                           json={"model": model, "messages": [{"role": "user", "content": "test"}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_evaluation_target"
