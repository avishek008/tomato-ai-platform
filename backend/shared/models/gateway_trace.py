"""Final request metadata. API key IDs remain historical identifiers."""
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class GatewayTrace(Base):
    __tablename__ = "gateway_traces"
    __table_args__ = (
        sa.Index("ix_gateway_traces_team_time", "team_id", "ended_at", "request_id"),
        sa.CheckConstraint("duration_ms >= 0 AND attempts >= 0", name="ck_trace_metrics"),
        sa.CheckConstraint("http_status BETWEEN 100 AND 599", name="ck_trace_http"),
        sa.CheckConstraint("outcome IN ('success','rejected','error','cancelled')",
                           name="ck_trace_outcome"),
        sa.CheckConstraint("cache IN ('HIT','MISS','BYPASS')", name="ck_trace_cache"),
        sa.CheckConstraint("provider IN ('groq','gemini','openrouter','mock-primary','mock-secondary')",
                           name="ck_trace_provider"),
    )

    team_id: Mapped[UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"),
                                        primary_key=True)
    request_id: Mapped[UUID] = mapped_column(sa.Uuid, primary_key=True)
    api_key_id: Mapped[UUID] = mapped_column(sa.Uuid)
    ended_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(sa.String(16))
    http_status: Mapped[int | None] = mapped_column(sa.Integer)
    duration_ms: Mapped[int] = mapped_column(sa.Integer)
    provider: Mapped[str | None] = mapped_column(sa.String(32))
    cache: Mapped[str | None] = mapped_column(sa.String(8))
    streaming: Mapped[bool] = mapped_column(sa.Boolean)
    fallback: Mapped[bool] = mapped_column(sa.Boolean)
    attempts: Mapped[int] = mapped_column(sa.Integer)
