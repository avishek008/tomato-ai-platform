"""Tenant-bound evaluation jobs. No database transaction spans an HTTP call."""
import asyncio

from sqlalchemy import select

from backend.shared.models import APIKey, Team
from backend.shared.security import hash_api_key
from . import jobs
from .eval_gateway import invoke
from .runner import run


class WorkerAccessError(Exception):
    pass


class Stopped(Exception):
    pass


async def _team(db, key):
    team_id = await db.scalar(select(APIKey.team_id).join(Team, Team.id == APIKey.team_id)
                              .where(APIKey.key_hash == hash_api_key(key),
                                     APIKey.is_active.is_(True), Team.is_active.is_(True)))
    if team_id is None:
        raise WorkerAccessError("Active team key required")
    return team_id


async def process_one(sessions, client, key, *, mode="mock"):
    if mode not in ("mock", "live"):
        raise ValueError("Unknown mode")
    async with sessions.begin() as db:
        tid = await _team(db, key)
        await jobs.expire_stale(db, team_id=tid)
        work = await jobs.claim(db, team_id=tid)
    if work is None:
        return "idle"
    scope = dict(team_id=tid, job_id=work.job_id)

    async def before_call():
        async with sessions.begin() as db:
            if await jobs.state(db, **scope) != "running":
                raise Stopped()
            if await _team(db, key) != tid:
                raise WorkerAccessError("Team credential changed")

    async def send(call):
        return await invoke(client, key, call, mode=mode)

    try:
        async with sessions.begin() as db:
            revisions = await jobs.revisions(db, tid, work.prompt_id, work.plan)
        results = await run(work.plan, team_id=tid, prompt_id=work.prompt_id,
                            revisions=revisions, invoke=send, before_call=before_call)
        async with sessions.begin() as db:
            saved = await jobs.complete(db, **scope, results=results)
        return "completed" if saved else "stopped"
    except Stopped:
        return "stopped"
    except (Exception, asyncio.CancelledError):
        async with sessions.begin() as db:
            await jobs.fail(db, **scope)
        raise
