"""Read-only administrator projections. Money is serialized as decimal strings."""
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

Status = Literal["reserved", "pending_reconciliation", "settled", "released"]


class Balance(BaseModel):
    team_id: UUID
    is_active: bool
    budget_inr: Decimal
    spent_inr: Decimal
    reserved_inr: Decimal
    remaining_inr: Decimal
    token_budget: int
    used_tokens: int
    reserved_tokens: int
    remaining_tokens: int
    updated_at: datetime


def balance(row):
    # Preserve negative balances after actual usage exceeds estimates.
    with localcontext() as ctx:
        ctx.prec = 32
        return Balance(**row,
            remaining_inr=row["budget_inr"] - row["spent_inr"] - row["reserved_inr"],
            remaining_tokens=row["token_budget"] - row["used_tokens"] - row["reserved_tokens"])


class ProviderUsage(BaseModel):
    provider: str
    attempts: int
    requests: int
    settled: int
    released: int
    reserved: int
    pending: int
    spent_inr: Decimal
    used_tokens: int
    held_inr: Decimal
    held_tokens: int
    pending_inr: Decimal
    pending_tokens: int


class Attempt(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    request_id: UUID
    attempt_number: int
    api_key_id: UUID
    provider: str
    model: str
    status: Status
    reserved_inr: Decimal
    reserved_tokens: int
    actual_inr: Decimal | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    created_at: datetime
    expires_at: datetime
    settled_at: datetime | None


class AttemptPage(BaseModel):
    items: list[Attempt]
    next_cursor: UUID | None
