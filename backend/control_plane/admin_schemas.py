from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


class TeamCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    rpm: int = Field(default=60, strict=True, ge=0, le=2147483647)
    token_budget: int = Field(default=1000000, strict=True, ge=0, le=9223372036854775807)
    budget_inr: Decimal = Field(default=Decimal("1000.00"), ge=0, max_digits=18,
                                decimal_places=6, allow_inf_nan=False)
    routing_policy: Literal["cheapest", "fastest", "best_quality"] = "cheapest"
    blocked_topics: list[Topic] = Field(default_factory=list, max_length=128)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.isprintable():
            raise ValueError("Invalid team name")
        return value

    @field_validator("blocked_topics")
    @classmethod
    def unique_topics(cls, topics):
        from backend.gateway.guardrails.topics import normalize
        normalized = {normalize(t) for t in topics}
        if any(not t.isprintable() for t in topics) or "" in normalized or len(normalized) != len(topics):
            raise ValueError("Invalid or duplicate topic")
        return topics


class TeamView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    rpm: int
    token_budget: int
    budget_inr: Decimal
    routing_policy: str
    blocked_topics: list[str]
    is_active: bool
    created_at: datetime


class TeamPage(BaseModel):
    items: list[TeamView]
    next_cursor: UUID | None
