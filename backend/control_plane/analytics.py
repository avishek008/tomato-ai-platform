"""Administrator-only reporting. Windows include start and exclude end."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text

from backend.shared.database import get_db
from backend.shared.models import Team
from .analytics_query import TeamPage, Window, metrics, query

router = APIRouter(prefix="/api/admin/analytics")


async def report(group, window, db):
    sql, params = query(group, window)
    async with db.begin():
        await db.execute(text("SET LOCAL statement_timeout = '3s'"))
        if window.team_id is not None:
            if await db.scalar(select(Team.id).where(Team.id == window.team_id)) is None:
                raise HTTPException(404, "Team not found")
        result = await db.execute(text(sql), params)
        rows = [metrics(row) for row in result.mappings()]
    bounds = dict(start=window.start, end=window.end)
    if group == "summary":
        return dict(**bounds, **rows[0])
    name = {"teams":"team_id", "providers":"provider", "daily":"day"}[group]
    for row in rows:
        row[name] = row.pop("bucket")
    if group == "teams":
        limit = window.limit
        cursor = rows[limit - 1]["team_id"] if len(rows) > limit else None
        return dict(**bounds, items=rows[:limit], next_cursor=cursor)
    return dict(**bounds, items=rows)


@router.get("/summary")
async def summary(filters: Annotated[Window, Query()], db=Depends(get_db)):
    return await report("summary", filters, db)


@router.get("/teams")
async def teams(filters: Annotated[TeamPage, Query()], db=Depends(get_db)):
    return await report("teams", filters, db)


@router.get("/providers")
async def providers(filters: Annotated[Window, Query()], db=Depends(get_db)):
    return await report("providers", filters, db)


@router.get("/daily")
async def daily(filters: Annotated[Window, Query()], db=Depends(get_db)):
    return await report("daily", filters, db)
