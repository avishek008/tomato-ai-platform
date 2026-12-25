"""Current balances, all-time provider rollups and newest-first billing history."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text, tuple_

from backend.shared.database import get_db
from backend.shared.models import BudgetReservation as R, Team
from .budget_views import Attempt, AttemptPage, Balance, ProviderUsage, Status, balance

router = APIRouter(prefix="/api/admin/teams/{team_id}/budget")


@router.get("")
async def current_budget(team_id: UUID, db=Depends(get_db)) -> Balance:
    async with db.begin():
        result = await db.execute(text("""
            SELECT t.id AS team_id, t.is_active, t.budget_inr, t.token_budget,
                   u.spent_inr, u.reserved_inr, u.used_tokens, u.reserved_tokens, u.updated_at
            FROM teams t LEFT JOIN team_budget_usage u ON u.team_id=t.id
            WHERE t.id=:team
        """), {"team": team_id})
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Team not found")
        if row["updated_at"] is None:
            raise HTTPException(503, "Team usage unavailable")
        return balance(dict(row))


async def _check_team(db, team_id):
    if await db.scalar(select(Team.id).where(Team.id == team_id)) is None:
        raise HTTPException(404, "Team not found")


@router.get("/providers")
async def by_provider(team_id: UUID, db=Depends(get_db)) -> list[ProviderUsage]:
    async with db.begin():
        await _check_team(db, team_id)
        await db.execute(text("SET LOCAL statement_timeout = '3s'"))
        rows = await db.execute(text("""
            SELECT provider, count(*) AS attempts, count(DISTINCT request_id) AS requests,
              count(*) FILTER (WHERE status='settled') AS settled,
              count(*) FILTER (WHERE status='released') AS released,
              count(*) FILTER (WHERE status='reserved') AS reserved,
              count(*) FILTER (WHERE status='pending_reconciliation') AS pending,
              coalesce(sum(actual_inr) FILTER (WHERE status='settled'),0) AS spent_inr,
              coalesce(sum(total_tokens) FILTER (WHERE status='settled'),0) AS used_tokens,
              coalesce(sum(reserved_inr) FILTER
                (WHERE status IN ('reserved','pending_reconciliation')),0) AS held_inr,
              coalesce(sum(reserved_tokens) FILTER
                (WHERE status IN ('reserved','pending_reconciliation')),0) AS held_tokens,
              coalesce(sum(reserved_inr) FILTER
                (WHERE status='pending_reconciliation'),0) AS pending_inr,
              coalesce(sum(reserved_tokens) FILTER
                (WHERE status='pending_reconciliation'),0) AS pending_tokens
            FROM budget_reservations WHERE team_id=:team
            GROUP BY provider ORDER BY provider
        """), {"team": team_id})
        return [ProviderUsage.model_validate(dict(row)) for row in rows.mappings()]


@router.get("/reservations")
async def history(team_id: UUID, status: Status | None = None,
                  provider: str | None = Query(None, min_length=1, max_length=100),
                  request_id: UUID | None = None, api_key_id: UUID | None = None,
                  cursor: UUID | None = None, limit: int = Query(25, ge=1, le=100),
                  db=Depends(get_db)) -> AttemptPage:
    async with db.begin():
        await _check_team(db, team_id)
        await db.execute(text("SET LOCAL statement_timeout = '3s'"))
        stmt = select(R).where(R.team_id == team_id)
        for field, value in ((R.status, status), (R.provider, provider),
                             (R.request_id, request_id), (R.api_key_id, api_key_id)):
            if value is not None:
                stmt = stmt.where(field == value)
        if cursor is not None:
            ts = await db.scalar(select(R.created_at).where(R.team_id == team_id, R.id == cursor))
            if ts is None:
                raise HTTPException(422, "Invalid reservation cursor")
            stmt = stmt.where(tuple_(R.created_at, R.id) < (ts, cursor))
        rows = (await db.scalars(stmt.order_by(R.created_at.desc(), R.id.desc())
                                 .limit(limit + 1))).all()
        items = [Attempt.model_validate(r) for r in rows[:limit]]
        return AttemptPage(items=items, next_cursor=items[-1].id if len(rows) > limit else None)
