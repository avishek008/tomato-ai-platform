"""Group request metadata and settled charges without multiplying either side."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid")
    team_id: UUID | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None

    @model_validator(mode="after")
    def bounds(self):
        try:
            self.end = (self.end or datetime.now(UTC)).astimezone(UTC)
            self.start = (self.start or self.end - timedelta(days=1)).astimezone(UTC)
        except OverflowError:
            raise ValueError("Invalid window") from None
        if not timedelta() < self.end - self.start <= timedelta(days=31):
            raise ValueError("Use a positive interval of at most 31 days")
        return self


class TeamPage(Window):
    cursor: UUID | None = None
    limit: int = 25

    @model_validator(mode="after")
    def page_size(self):
        if not 1 <= self.limit <= 100:
            raise ValueError("Invalid page size")
        return self


Group = Literal["summary", "teams", "providers", "daily"]


def query(group: Group, window: Window):
    params = {"lo": window.start, "hi": window.end}
    scope = ""
    if window.team_id is not None:
        scope = " AND team_id = :team"
        params["team"] = window.team_id
    if group == "teams" and window.cursor is not None:
        scope += " AND team_id > :cursor"
        params["cursor"] = window.cursor
    key = {"summary": "", "teams": "team_id", "providers": "provider",
           "daily": "CAST(time_at AT TIME ZONE 'UTC' AS date)"}[group]
    prefix = f"{key} AS bucket," if key else ""
    suffix = " GROUP BY 1 ORDER BY 1" if key else ""
    if group == "teams":
        params["take"] = window.limit + 1
        suffix += " LIMIT :take"
    sql = f"""
        WITH activity AS (
            SELECT team_id, provider, ended_at AS time_at, outcome, duration_ms,
                   streaming, fallback, cache, NULL::numeric AS cost, NULL::bigint AS tokens
            FROM gateway_traces
            WHERE ended_at >= :lo AND ended_at < :hi {scope}
            UNION ALL
            SELECT team_id, provider, settled_at, NULL, NULL, NULL, NULL, NULL,
                   actual_inr, total_tokens
            FROM budget_reservations
            WHERE status='settled' AND settled_at >= :lo AND settled_at < :hi {scope}
        )
        SELECT {prefix}
            count(outcome) AS traced_requests,
            count(*) FILTER (WHERE outcome='success') AS successes,
            count(*) FILTER (WHERE outcome='error') AS errors,
            count(*) FILTER (WHERE outcome='cancelled') AS cancelled,
            count(*) FILTER (WHERE outcome='rejected') AS rejected,
            count(*) FILTER (WHERE streaming) AS streams,
            count(*) FILTER (WHERE fallback) AS fallbacks,
            count(*) FILTER (WHERE cache='HIT') AS cache_hits,
            count(*) FILTER (WHERE cache='MISS') AS cache_misses,
            percentile_cont(0.50) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
            count(cost) AS settled_attempts,
            coalesce(sum(cost), 0) AS spent_inr,
            coalesce(sum(tokens), 0) AS used_tokens
        FROM activity {suffix}
    """
    return sql, params


def metrics(row):
    row = dict(row)
    eligible = row["cache_hits"] + row["cache_misses"]
    row["cache_hit_rate"] = row["cache_hits"] / eligible if eligible else None
    row["success_rate"] = row["successes"] / row["traced_requests"] if row["traced_requests"] else None
    row["spent_inr"] = format(row["spent_inr"], "f")
    row["used_tokens"] = int(row["used_tokens"])
    return row
