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
    detail = rows[0]
    # Authenticated detail reads only. Never join by request_id alone.
    attempts = await read(db, """
        SELECT attempt_number, provider, model, status, total_tokens, actual_inr
        FROM budget_reservations
        WHERE team_id=:team AND api_key_id=:key AND request_id=:rid
        ORDER BY attempt_number""", dict(params, rid=request_id))
    return dict(detail, **trace_usage(detail, attempts))


def trace_usage(detail, attempts):
    """Expose recorded attempts only. Preserve exact INR and unknown usage."""
    from decimal import Decimal

    ordered = sorted(attempts, key=lambda a: a["attempt_number"])
    route = [dict(attempt=a["attempt_number"], provider=a["provider"],
                  model=a["model"], status=a["status"]) for a in ordered]
    settled = [a for a in ordered if a["status"] == "settled"
               and a["total_tokens"] is not None and a["actual_inr"] is not None]
    incomplete = (len(ordered) < detail["attempts"] or
                  len(settled) + sum(a["status"] == "released" for a in ordered) != len(ordered))
    if not ordered:
        cached = detail["cache"] == "HIT" and not detail["attempts"]
        return dict(route=[], accounting="cache" if cached else "unavailable",
                    settled_tokens=0 if cached else None, settled_inr="0" if cached else None)
    known = bool(settled) or not incomplete
    amount = sum((Decimal(str(a["actual_inr"])) for a in settled), Decimal("0"))
    return dict(route=route, accounting="partial" if incomplete else "complete",
                settled_tokens=sum(a["total_tokens"] for a in settled) if known else None,
                settled_inr=format(amount, "f") if known else None)
