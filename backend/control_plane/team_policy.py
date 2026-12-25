"""Validate partial changes against the same rules as team creation."""
from decimal import Decimal, localcontext
from pydantic import BaseModel, ConfigDict, model_validator

from .admin_schemas import TeamCreate


class TeamPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    rpm: int | None = None
    budget_inr: Decimal | None = None
    token_budget: int | None = None
    routing_policy: str | None = None
    blocked_topics: list[str] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_changes(cls, data):
        if not isinstance(data, dict) or not data:
            raise ValueError("Expected a nonempty team update")
        if any(value is None for value in data.values()):
            raise ValueError("Team settings cannot be null")
        # Validate supplied fields only. Never write TeamCreate defaults.
        validated = TeamCreate.model_validate({"name": "Unchanged", **data})
        return {key: getattr(validated, key) for key in data}


def budget_conflict(changes, usage):
    with localcontext() as context:
        context.prec = 32
        if "budget_inr" in changes and changes["budget_inr"] < usage.spent_inr + usage.reserved_inr:
            return "inr_below_committed"
    if "token_budget" in changes and changes["token_budget"] < usage.used_tokens + usage.reserved_tokens:
        return "tokens_below_committed"
    return None
