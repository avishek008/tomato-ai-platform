"""Team-scoped evaluation management. Only the worker executes inference."""
from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.evaluations import jobs
from backend.evaluations.runner import Plan, summarize
from backend.shared.database import get_db
from backend.shared.models import Prompt, Team

router = APIRouter(prefix="/api/admin/teams/{team_id}/evaluations")
DB = Annotated[AsyncSession, Depends(get_db)]
Status = Literal["queued", "running", "completed", "cancelled", "failed"]
J = jobs.J


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    prompt_id: UUID
    plan: Plan


async def _job(db, team_id, job_id):
    row = (await db.execute(select(J).where(jobs.scope(team_id, job_id)))).mappings().first()
    if row is None:
        raise HTTPException(404, "Evaluation not found")
    return row


def _view(row):
    plan = row.plan
    return dict(id=row.id, prompt_id=row.prompt_id, status=row.status,
                created_at=row.created_at, started_at=row.started_at, finished_at=row.finished_at,
                versions=plan["versions"], models=plan["models"], max_tokens=plan["max_tokens"],
                case_count=len(plan["cases"]),
                planned_calls=len(plan["versions"]) * len(plan["models"]) * len(plan["cases"]))


@router.post("", status_code=202)
async def submit(team_id: UUID, payload: Submission, db: DB):
    async with db.begin():
        team = await db.get(Team, team_id)
        if team is None:
            raise HTTPException(404, "Team not found")
        if not team.is_active:
            raise HTTPException(409, detail={"code": "team_suspended"})
        if await db.get(Prompt, (team_id, payload.prompt_id)) is None:
            raise HTTPException(404, "Prompt not found")
        try:
            jid = await jobs.enqueue(db, team_id=team_id, prompt_id=payload.prompt_id,
                                     plan=payload.plan)
        except ValueError:
            raise HTTPException(422, detail={"code": "invalid_evaluation_plan"}) from None
        return _view(await _job(db, team_id, jid))


@router.get("")
async def list_jobs(team_id: UUID, db: DB, status: Status | None = None,
                    prompt_id: UUID | None = None, cursor: UUID | None = None,
                    limit: int = Query(20, ge=1, le=50)):
    async with db.begin():
        if await db.get(Team, team_id) is None:
            raise HTTPException(404, "Team not found")
        stmt = select(J.c.id, J.c.prompt_id, J.c.status, J.c.created_at,
                      J.c.started_at, J.c.finished_at).where(J.c.team_id == team_id)
        if status is not None:
            stmt = stmt.where(J.c.status == status)
        if prompt_id is not None:
            stmt = stmt.where(J.c.prompt_id == prompt_id)
        if cursor is not None:
            stamp = await db.scalar(select(J.c.created_at).where(jobs.scope(team_id, cursor)))
            if stamp is None:
                raise HTTPException(422, "Invalid cursor")
            stmt = stmt.where((J.c.created_at < stamp) |
                              ((J.c.created_at == stamp) & (J.c.id < cursor)))
        rows = (await db.execute(stmt.order_by(J.c.created_at.desc(), J.c.id.desc())
                                 .limit(limit + 1))).mappings().all()
        return dict(items=[dict(r) for r in rows[:limit]],
                    next_cursor=rows[limit - 1].id if len(rows) > limit else None)


@router.get("/{job_id}")
async def detail(team_id: UUID, job_id: UUID, db: DB):
    async with db.begin():
        return _view(await _job(db, team_id, job_id))


@router.post("/{job_id}/cancel")
async def cancel(team_id: UUID, job_id: UUID, db: DB):
    async with db.begin():
        changed = await jobs.cancel(db, team_id=team_id, job_id=job_id)
        row = await _job(db, team_id, job_id)
        if not changed and row.status != "cancelled":
            raise HTTPException(409, detail={"code": "evaluation_already_finished"})
        return _view(row)


@router.get("/{job_id}/results")
async def results(team_id: UUID, job_id: UUID, db: DB):
    async with db.begin():
        row = await _job(db, team_id, job_id)
        if row.status != "completed":
            raise HTTPException(409, detail={"code": "results_unavailable", "status": row.status})
        scores = await jobs.scores(db, team_id=team_id, job_id=job_id)
        return dict(job_id=job_id, summary=summarize(scores), items=[asdict(r) for r in scores])
