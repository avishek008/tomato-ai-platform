"""Bounded time windows and deterministic keyset pagination for request traces."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    provider: Literal["groq", "gemini", "openrouter", "mock-primary", "mock-secondary"] | None = None
    outcome: Literal["success", "error", "cancelled", "rejected"] | None = None
    cache: Literal["HIT", "MISS", "BYPASS"] | None = None
    streaming: bool | None = None
    fallback: bool | None = None


def window(filters, cursor=None):
    upper = filters.end if filters.end is not None else datetime.now(UTC)
    lower = filters.start
    before = None
    try:
        if cursor is not None:
            lo, hi, ts, key = cursor.split("|")
            lo, hi, ts = (datetime.fromisoformat(v) for v in (lo, hi, ts))
            if any(v.tzinfo is None for v in (lo, hi, ts)) or not lo <= ts < hi:
                raise ValueError
            if (lower is not None and lo != lower) or (filters.end is not None and hi != upper):
                raise ValueError
            lower, upper, before = lo, hi, (ts, UUID(key))
        lower = lower or upper - timedelta(days=1)
        if not timedelta(0) < upper - lower <= timedelta(days=31):
            raise ValueError
        lower, upper = lower.astimezone(UTC), upper.astimezone(UTC)
        if before:
            before = (before[0].astimezone(UTC), before[1])
    except (ValueError, OverflowError):
        raise HTTPException(422, "Invalid cursor or time range. Maximum window is 31 days.") from None
    return lower, upper, before


def next_cursor(lower, upper, row):
    return "|".join((lower.isoformat(), upper.isoformat(), row["ended_at"].isoformat(),
                     str(row["request_id"])))
