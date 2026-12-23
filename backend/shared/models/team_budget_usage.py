import uuid

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    func,
    text,
)

from sqlalchemy.dialects.postgresql import UUID

from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.models.base import Base


class TeamBudgetUsage(Base):
    """Current budget consumption and reservations for a team."""

    __tablename__ = "team_budget_usage"

    __table_args__ = (
        CheckConstraint(
            "spent_inr >= 0 AND spent_inr <> 'NaN'::numeric",
            name="ck_usage_spent_inr_nonnegative",
        ),
        CheckConstraint(
            "reserved_inr >= 0 AND reserved_inr <> 'NaN'::numeric",
            name="ck_usage_reserved_inr_nonnegative",
        ),
        CheckConstraint(
            "used_tokens >= 0",
            name="ck_usage_used_tokens_nonnegative",
        ),
        CheckConstraint(
            "reserved_tokens >= 0",
            name="ck_usage_reserved_tokens_nonnegative",
        ),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "teams.id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    spent_inr: Mapped[Decimal] = mapped_column(
        Numeric(24, 12),
        nullable=False,
        default=Decimal("0"),
        server_default=text("0"),
    )

    reserved_inr: Mapped[Decimal] = mapped_column(
        Numeric(24, 12),
        nullable=False,
        default=Decimal("0"),
        server_default=text("0"),
    )

    used_tokens: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    reserved_tokens: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )