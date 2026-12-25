"""Read-only trace API. Authorization is recomputed for every page and lookup."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.gateway.auth import get_current_tenant
from backend.gateway.limits.dependencies import enforce_rate_limit
from backend.shared.database import get_db
from backend.shared.redis_client import get_redis
from .filters import Filters, next_cursor, window

router = APIRouter(prefix="/v1/traces", tags=["Request traces"])
_COLUMNS = """request_id, ended_at, outcome, http_status, duration_ms,
              provider, cache, streaming, fallback, attempts"""
_SCOPE = "team_id = :team AND api_key_id = :key"


async def authorize(response: Response, tenant=Depends(get_current_tenant), redis=Depends(get_redis)):
    await enforce_rate_limit(tenant=tenant, redis=redis, response=response)
    response.headers["Cache-Control"] = "private, no-store"
    return {"team": tenant.team_id, "key": tenant.api_key_id}


def conditions(params, filters, cursor=None):
    lo, hi, before = window(filters, cursor)
    params.update(lo=lo, hi=hi)
    clauses = [_SCOPE, "ended_at >= :lo", "ended_at < :hi"]
    for key in ("provider", "outcome", "cache", "streaming", "fallback"):
        value = getattr(filters, key)
        if value is not None:
            clauses.append(f"{key} = :{key}")
            params[key] = value
    if before:
        clauses.append("(ended_at, request_id) < (:ts, :rid)")
        params.update(ts=before[0], rid=before[1])
    return " AND ".join(clauses)


async def read(db, sql, params):
    try:
        async with db.begin():
            await db.execute(text("SET LOCAL statement_timeout = '2s'"))
            result = await db.execute(text(sql), params)
            return [dict(row) for row in result.mappings()]
    except SQLAlchemyError:
        raise HTTPException(503, "Trace storage unavailable") from None


class Page(Filters):
    limit: int = Field(default=25, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=200)


@router.get("")
async def list_traces(filters: Annotated[Page, Query()], params=Depends(authorize), db=Depends(get_db)):
    where = conditions(params, filters, filters.cursor)
    params["take"] = filters.limit + 1
    rows = await read(db, f"""SELECT {_COLUMNS} FROM gateway_traces WHERE {where}
        ORDER BY ended_at DESC, request_id DESC LIMIT :take""", params)
    items = rows[:filters.limit]
    cursor = next_cursor(params["lo"], params["hi"], items[-1]) if len(rows) > len(items) else None
    return dict(items=items, next_cursor=cursor, start=params["lo"], end=params["hi"])


@router.get("/summary")
async def summary(filters: Annotated[Filters, Query()], params=Depends(authorize), db=Depends(get_db)):
    where = conditions(params, filters)
    rows = await read(db, f"""
        SELECT count(*) AS total,
          count(*) FILTER (WHERE outcome='success') AS successes,
          count(*) FILTER (WHERE outcome='error') AS errors,
          count(*) FILTER (WHERE outcome='rejected') AS rejected,
          count(*) FILTER (WHERE outcome='cancelled') AS cancelled,
          count(*) FILTER (WHERE cache='HIT') AS cache_hits,
          count(*) FILTER (WHERE cache='MISS') AS cache_misses,
          count(*) FILTER (WHERE fallback) AS fallbacks,
          count(*) FILTER (WHERE streaming) AS streams,
          percentile_cont(0.50) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
          percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
        FROM gateway_traces WHERE {where}""", params)
    row = rows[0]
    eligible = row["cache_hits"] + row["cache_misses"]
    return dict(row, start=params["lo"], end=params["hi"],
                cache_hit_rate=row["cache_hits"] / eligible if eligible else None)


@router.get("/{request_id}")
async def trace_detail(request_id: UUID, params=Depends(authorize), db=Depends(get_db)):
    rows = await read(db, f"SELECT {_COLUMNS} FROM gateway_traces WHERE {_SCOPE} AND request_id=:rid",
                      dict(params, rid=request_id))
    if not rows:
        raise HTTPException(404, "Trace not found")
    return rows[0]
