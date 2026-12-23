from decimal import Decimal

from pydantic import BaseModel, Field


class EvalTeamRequest(BaseModel):

    rpm: int = Field(
        default=60,
        ge=0,
        le=2147483647,
    )

    budget_inr: Decimal = Field(
        default=Decimal("1000.00"),
        ge=0,
        max_digits=18,
        decimal_places=6,
    )

    blocked_topics: list[str] = Field(
        default_factory=list,
    )


class EvalTeamResponse(BaseModel):

    api_key: str


class EvalProvidersResponse(BaseModel):

    providers: list[str]