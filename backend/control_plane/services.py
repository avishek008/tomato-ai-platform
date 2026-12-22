import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.schemas import (
    EvalTeamRequest,
    EvalTeamResponse,
)

from backend.shared.models import Team, APIKey

from backend.shared.security import (
    generate_api_key,
    get_api_key_prefix,
    hash_api_key,
)


async def create_eval_team(
    session: AsyncSession,
    payload: EvalTeamRequest,
) -> EvalTeamResponse:

    # Generate the original API key
    raw_api_key = generate_api_key()

    # Prepare the database representation
    key_hash = hash_api_key(raw_api_key)
    key_prefix = get_api_key_prefix(raw_api_key)

    async with session.begin():

        # Create the team
        team = Team(
            name=f"eval-team-{uuid.uuid4().hex[:12]}",
            rpm=payload.rpm,
            budget_inr=payload.budget_inr,
            blocked_topics=payload.blocked_topics,
            routing_policy="cheapest",
            is_active=True,
        )

        session.add(team)

        # Execute the INSERT and obtain the generated team ID
        await session.flush()

        # Create the associated API key
        api_key = APIKey(
            team_id=team.id,
            name="Evaluation Key",
            key_prefix=key_prefix,
            key_hash=key_hash,
            is_active=True,
        )

        session.add(api_key)

    # Return the original key after a successful commit
    return EvalTeamResponse(
        api_key=raw_api_key
    )