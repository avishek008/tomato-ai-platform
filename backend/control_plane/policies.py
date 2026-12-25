from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.shared.config import get_settings
from backend.shared.database import get_db
from backend.shared.models import Team
from .policy_preview import Policy, Preview, Result, preview

router = APIRouter(prefix="/api/admin/teams/{team_id}/policy")


class CurrentPolicy(BaseModel):
    team_id: UUID
    is_active: bool
    routing_policy: Policy
    blocked_topics: list[str]


async def current(team_id: UUID, db=Depends(get_db)) -> CurrentPolicy:
    async with db.begin():
        team = await db.get(Team, team_id)
        if team is None:
            raise HTTPException(404, "Team not found")
        return CurrentPolicy(team_id=team.id, is_active=team.is_active,
                             routing_policy=team.routing_policy, blocked_topics=team.blocked_topics)


@router.get("")
async def policy(team: CurrentPolicy = Depends(current)) -> CurrentPolicy:
    return team


@router.post("/preview")
async def dry_run(payload: Preview, team: CurrentPolicy = Depends(current)) -> Result:
    try:
        return preview(team, payload, get_settings())
    except ValueError:
        raise HTTPException(503, "Routing configuration unavailable") from None
