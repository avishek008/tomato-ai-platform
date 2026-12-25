from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import insert, text, update
from sqlalchemy.exc import IntegrityError

from backend.evaluations import jobs
from backend.evaluations.runner import Case, Plan, Result
from backend.shared.models import Team, Prompt, PromptVersion

pytestmark = pytest.mark.anyio


async def setup(db):
    tid = await db.scalar(insert(Team).values(
        name=f"eval-{uuid4().hex[:12]}", rpm=60, budget_inr=Decimal("500"),
        routing_policy="cheapest", blocked_topics=[], is_active=True,
    ).returning(Team.id))
    pid = await db.scalar(insert(Prompt).values(team_id=tid, slug="orders").returning(Prompt.id))
    for version in (1, 2):
        await db.execute(insert(PromptVersion).values(team_id=tid, prompt_id=pid,
                         version=version, system_template="", user_template="{{question}}"))
    return tid, pid


def plan():
    return Plan(versions=[1, 2], models=["demo-a"], cases=[
        Case(key="refund", values={"question": "Return order"}, expected="refund")])


def results():
    return [Result(v, "demo-a", "refund", "pass", 25, uuid4()) for v in (1, 2)]


@pytest.fixture
async def queued(db_connection):
    tid, pid = await setup(db_connection)
    jid = await jobs.enqueue(db_connection, team_id=tid, prompt_id=pid, plan=plan())
    return dict(team_id=tid, job_id=jid)


async def test_round_trip(db_connection, queued):
    db = db_connection
    assert await jobs.state(db, **queued) == "queued"
    work = await jobs.claim(db, team_id=queued["team_id"])
    assert work.plan == plan() and work.job_id == queued["job_id"]
    assert await jobs.state(db, **queued) == "running"
    rows = results()
    assert await jobs.complete(db, **queued, results=rows)
    assert await jobs.state(db, **queued) == "completed"
    assert await jobs.scores(db, **queued) == rows
    assert not await jobs.complete(db, **queued, results=rows)
    assert not await jobs.cancel(db, **queued)


async def test_claim_once(db_connection, queued):
    tid = queued["team_id"]
    assert await jobs.claim(db_connection, team_id=tid)
    assert await jobs.claim(db_connection, team_id=tid) is None


async def test_isolation(db_connection, queued):
    db = db_connection
    other, _ = await setup(db)
    foreign = dict(queued, team_id=other)
    assert await jobs.claim(db, team_id=other) is None
    assert await jobs.state(db, **foreign) is None
    assert not await jobs.cancel(db, **foreign)
    await jobs.claim(db, team_id=queued["team_id"])
    assert not await jobs.complete(db, **foreign, results=results())
    assert await jobs.complete(db, **queued, results=results())
    assert await jobs.scores(db, **foreign) == []


async def test_unknown_version(db_connection):
    tid, pid = await setup(db_connection)
    data = plan()
    data.versions = [3]
    with pytest.raises(ValueError):
        await jobs.enqueue(db_connection, team_id=tid, prompt_id=pid, plan=data)
    assert await jobs.claim(db_connection, team_id=tid) is None


async def test_foreign_prompt(db_connection):
    tid, _ = await setup(db_connection)
    _, pid = await setup(db_connection)
    with pytest.raises(ValueError):
        await jobs.enqueue(db_connection, team_id=tid, prompt_id=pid, plan=plan())


async def test_invalid_dataset(db_connection):
    tid, pid = await setup(db_connection)
    for values in ({}, {"question": "bad\x00"}, {str(i): "x"*8100 for i in range(32)}):
        data = plan()
        data.cases[0].values = values
        with pytest.raises(ValueError):
            await jobs.enqueue(db_connection, team_id=tid, prompt_id=pid, plan=data)
    assert await jobs.claim(db_connection, team_id=tid) is None


@pytest.mark.parametrize("started", [True, False])
async def test_cancel(db_connection, queued, started):
    db = db_connection
    if started:
        await jobs.claim(db, team_id=queued["team_id"])
    assert await jobs.cancel(db, **queued)
    assert not await jobs.complete(db, **queued, results=results())
    assert await jobs.claim(db, team_id=queued["team_id"]) is None
    assert await jobs.state(db, **queued) == "cancelled"


async def test_incomplete_matrix(db_connection, queued):
    db = db_connection
    await jobs.claim(db, team_id=queued["team_id"])
    for rows in (results()[:1], results()[:1]*2):
        with pytest.raises(ValueError):
            await jobs.complete(db, **queued, results=rows)
    assert await jobs.scores(db, **queued) == []
    assert await jobs.fail(db, **queued)
    assert not await jobs.fail(db, **queued)
    assert await jobs.state(db, **queued) == "failed"


async def test_failure_atomicity(db_connection, queued):
    db = db_connection
    await jobs.claim(db, team_id=queued["team_id"])
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await jobs.complete(db, **queued, results=[
                results()[0], Result(2, "demo-a", "refund", "pass", -1, None)])
    assert await jobs.state(db, **queued) == "running"
    assert await jobs.scores(db, **queued) == []


async def test_expiry(db_connection, queued):
    db = db_connection
    tid = queued["team_id"]
    await jobs.claim(db, team_id=tid)
    assert await jobs.expire_stale(db, team_id=tid) == []
    await db.execute(update(jobs.J).where(jobs.J.c.team_id == tid).values(
        started_at=text("now() - interval '4 hours'")))
    assert await jobs.expire_stale(db, team_id=tid) == [queued["job_id"]]
    assert await jobs.state(db, **queued) == "failed"
    assert await jobs.claim(db, team_id=tid) is None


async def test_app_grants(db_connection):
    assert await db_connection.scalar(text("""
        SELECT NOT has_column_privilege('tomato_app','public.evaluation_jobs','plan','UPDATE')
           AND has_column_privilege('tomato_app','public.evaluation_jobs','status','UPDATE')
           AND NOT has_any_column_privilege('tomato_app','public.evaluation_results','UPDATE')
           AND NOT has_table_privilege('tomato_app','public.evaluation_results','DELETE')
    """))
