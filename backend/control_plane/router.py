from typing import Annotated

from fastapi import APIRouter, Depends, Response

from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.schemas import (
    EvalTeamRequest,
    EvalTeamResponse,
)

from backend.control_plane.services import create_eval_team
from backend.shared.database import get_db


router = APIRouter(
    prefix="/api/eval",
    tags=["Evaluation"],
)


@router.post(
    "/team",
    response_model=EvalTeamResponse,
)
async def create_team(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db)],
    payload: EvalTeamRequest | None = None,
) -> EvalTeamResponse:

    team_config = payload or EvalTeamRequest()

    result = await create_eval_team(
        session=session,
        payload=team_config,
    )

    response.headers["Cache-Control"] = "no-store"

    return result