"""Administrative changes share a transaction with the budget floor check."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from backend.shared.database import get_db
from backend.shared.models import Team, TeamBudgetUsage
from .admin_schemas import TeamView
from .team_policy import TeamPatch, budget_conflict

router = APIRouter(prefix="/api/admin/teams")


async def _change(db, team_id, changes):
    try:
        async with db.begin():
            team = await db.scalar(select(Team).where(
                Team.id == team_id
            ).with_for_update(nowait=True))
            if team is None:
                raise HTTPException(404, "Team not found")
            if "budget_inr" in changes or "token_budget" in changes:
                usage = await db.scalar(select(TeamBudgetUsage).where(
                    TeamBudgetUsage.team_id == team_id
                ).with_for_update(nowait=True))
                if usage is None:
                    raise HTTPException(503, "Team usage unavailable")
                reason = budget_conflict(changes, usage)
                if reason:
                    raise HTTPException(409, detail={"code": reason})
            for key, value in changes.items():
                setattr(team, key, value)
            await db.flush()
            await db.refresh(team)
            return TeamView.model_validate(team)
    except DBAPIError as exc:
        state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
        if state == "55P03":
            raise HTTPException(409, detail={"code": "team_busy"},
                                headers={"Retry-After": "1"}) from None
        raise


@router.patch("/{team_id}")
async def update_team(team_id: UUID, payload: TeamPatch, db=Depends(get_db)) -> TeamView:
    return await _change(db, team_id, payload.model_dump(exclude_unset=True))


@router.post("/{team_id}/suspend")
async def suspend_team(team_id: UUID, db=Depends(get_db)) -> TeamView:
    return await _change(db, team_id, {"is_active": False})


@router.post("/{team_id}/activate")
async def activate_team(team_id: UUID, db=Depends(get_db)) -> TeamView:
    return await _change(db, team_id, {"is_active": True})
