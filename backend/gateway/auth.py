from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status

from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.shared.database import get_db
from backend.shared.models import APIKey, Team
from backend.shared.security import hash_api_key


bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="Tomato API Key",
)


@dataclass(frozen=True)
class TenantContext:

    team_id: UUID
    team_name: str
    api_key_id: UUID

    rpm: int
    budget_inr: Decimal
    token_budget: int

    routing_policy: str
    blocked_topics: tuple[str, ...]


def authentication_error() -> HTTPException:

    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid API key",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_tenant(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    session: Annotated[
        AsyncSession,
        Depends(get_db),
    ],
) -> TenantContext:

    # Verify credentials are present
    if credentials is None:
        raise authentication_error()

    raw_key = credentials.credentials

    # Calculate the stored representation
    key_digest = hash_api_key(raw_key)

    # Retrieve the key and its associated team
    query = (
        select(APIKey, Team)
        .join(Team, APIKey.team_id == Team.id)
        .where(
            APIKey.key_hash == key_digest,
            APIKey.is_active.is_(True),
        )
    )

    async with session.begin():

        result = await session.execute(query)

        row = result.one_or_none()

        if row is None:
            raise authentication_error()

        api_key, team = row

        # Verify that the team is active
        if not team.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Team is disabled",
            )

        tenant = TenantContext(
            team_id=team.id,
            team_name=team.name,
            api_key_id=api_key.id,
            rpm=team.rpm,
            budget_inr=team.budget_inr,
            token_budget=team.token_budget,
            routing_policy=team.routing_policy,
            blocked_topics=tuple(team.blocked_topics),
        )

    return tenant