"""Each operation runs in a caller-owned transaction. Never keep a lock during inference."""
import json
from dataclasses import asdict, dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import DateTime, func, insert, select, update

from backend.control_plane.prompt_templates import render
from backend.shared.models import EvaluationJob, EvaluationResult, PromptVersion
from .runner import Plan, Result, Revision

J = EvaluationJob.__table__
R = EvaluationResult.__table__
V = PromptVersion.__table__


@dataclass(frozen=True)
class Claim:
    team_id: UUID
    job_id: UUID
    prompt_id: UUID
    plan: Plan


def validated_plan(plan):
    checked = Plan.model_validate(plan.model_dump())
    raw = json.dumps(checked.model_dump(), ensure_ascii=False).encode()
    if len(raw) > 245760 or any("\x00" in s for c in checked.cases
                               for s in (c.expected, *c.values, *c.values.values())):
        raise ValueError("Invalid dataset or dataset too large")
    return checked


async def revisions(db, team_id, prompt_id, plan):
    rows = (await db.execute(select(V).where(
        V.c.team_id == team_id, V.c.prompt_id == prompt_id,
        V.c.version.in_(plan.versions)).order_by(V.c.version))).mappings().all()
    if len(rows) != len(plan.versions):
        raise ValueError("Unknown prompt revision")
    return [Revision(team_id, prompt_id, r.version, r.system_template, r.user_template) for r in rows]


async def enqueue(db, *, team_id: UUID, prompt_id: UUID, plan: Plan) -> UUID:
    plan = validated_plan(plan)
    for rev in await revisions(db, team_id, prompt_id, plan):
        for case in plan.cases:
            render(rev.system_template, rev.user_template, case.values)
    job_id = uuid4()
    await db.execute(insert(J).values(team_id=team_id, id=job_id, prompt_id=prompt_id,
                                      plan=plan.model_dump(mode="json")))
    return job_id


def scope(team_id, job_id):
    return (J.c.team_id == team_id) & (J.c.id == job_id)


async def claim(db, *, team_id: UUID) -> Claim | None:
    row = (await db.execute(select(J).where(
        J.c.team_id == team_id, J.c.status == "queued"
    ).order_by(J.c.created_at, J.c.id).limit(1).with_for_update(skip_locked=True))).mappings().first()
    if row is None:
        return None
    plan = Plan.model_validate(row.plan)
    await db.execute(update(J).where(scope(team_id, row.id)).values(
        status="running", started_at=func.clock_timestamp()))
    return Claim(team_id, row.id, row.prompt_id, plan)


async def state(db, *, team_id, job_id):
    return await db.scalar(select(J.c.status).where(scope(team_id, job_id)))


async def _end(db, team_id, job_id, status, allowed):
    return (await db.scalar(update(J).where(scope(team_id, job_id), J.c.status.in_(allowed))
                            .values(status=status, finished_at=func.clock_timestamp())
                            .returning(J.c.id))) is not None


async def cancel(db, *, team_id, job_id):
    return await _end(db, team_id, job_id, "cancelled", ("queued", "running"))


async def fail(db, *, team_id, job_id):
    return await _end(db, team_id, job_id, "failed", ("running",))


async def expire_stale(db, *, team_id, seconds=7200):
    if type(seconds) is not int or not 1 <= seconds <= 604800:
        raise ValueError("Invalid expiry")
    stmt = update(J).where(J.c.team_id == team_id, J.c.status == "running",
                           J.c.started_at < func.clock_timestamp(type_=DateTime(timezone=True)) - timedelta(seconds=seconds))
    rows = await db.execute(stmt.values(status="failed", finished_at=func.clock_timestamp())
                            .returning(J.c.id))
    return list(rows.scalars())


async def complete(db, *, team_id, job_id, results: list[Result]) -> bool:
    row = (await db.execute(select(J).where(scope(team_id, job_id), J.c.status == "running")
                            .with_for_update())).mappings().first()
    if row is None:
        return False
    plan = Plan.model_validate(row.plan)
    expected = {(v, m, c.key) for v in plan.versions for m in plan.models for c in plan.cases}
    if len(results) != len(expected) or {(r.version, r.model, r.case_key) for r in results} != expected:
        raise ValueError("Result matrix does not match stored plan")
    await db.execute(insert(R), [dict(team_id=team_id, job_id=job_id, prompt_id=row.prompt_id,
                                      **asdict(r)) for r in results])
    return await _end(db, team_id, job_id, "completed", ("running",))


async def scores(db, *, team_id, job_id) -> list[Result]:
    rows = await db.execute(select(R).where(R.c.team_id == team_id, R.c.job_id == job_id)
                            .order_by(R.c.version, R.c.model, R.c.case_key))
    return [Result(r.version, r.model, r.case_key, r.outcome, r.elapsed_ms, r.request_id)
            for r in rows.mappings()]
