from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Response,
)

from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.schemas import (
    EvalProvidersResponse,
    EvalTeamRequest,
    EvalTeamResponse,
)

from backend.control_plane.services import create_eval_team

from backend.gateway.providers.registry import (
    provider_registry,
)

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
    session: Annotated[
        AsyncSession,
        Depends(get_db),
    ],
    payload: EvalTeamRequest | None = None,
) -> EvalTeamResponse:

    team_config = payload or EvalTeamRequest()

    result = await create_eval_team(
        session=session,
        payload=team_config,
    )

    response.headers["Cache-Control"] = "no-store"

    return result


@router.get(
    "/providers",
    response_model=EvalProvidersResponse,
)
async def list_providers(
    request: Request,
) -> EvalProvidersResponse:

    registry = getattr(
        request.app.state,
        "provider_registry",
        provider_registry,
    )

    return EvalProvidersResponse(
        providers=registry.list_providers()
    )