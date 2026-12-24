"""One final metadata record per authenticated gateway request."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class RequestTrace(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    request_id: UUID
    team_id: UUID
    api_key_id: UUID
    ended_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    outcome: Literal["success", "rejected", "error", "cancelled"]
    http_status: int | None = Field(default=None, ge=100, le=599)
    duration_ms: int = Field(ge=0, le=2147483647)
    provider: Literal["groq", "gemini", "openrouter", "mock-primary", "mock-secondary"] | None = None
    cache: Literal["HIT", "MISS", "BYPASS"] | None = None
    streaming: bool = False
    fallback: bool = False
    attempts: int = Field(default=0, ge=0, le=2147483647)
