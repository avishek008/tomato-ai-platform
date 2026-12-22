import uuid

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    String,
    func,
)

from sqlalchemy.dialects.postgresql import JSONB, UUID

from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.shared.models.base import Base


if TYPE_CHECKING:
    from backend.shared.models.api_key import APIKey


class Team(Base):

    __tablename__ = "teams"

    __table_args__ = (
        CheckConstraint(
            "budget_inr >= 0",
            name="ck_teams_budget_nonnegative",
        ),
        CheckConstraint(
            "token_budget >= 0",
            name="ck_teams_token_budget_nonnegative",
        ),
        CheckConstraint(
            "rpm >= 0",
            name="ck_teams_rpm_nonnegative",
        ),
        CheckConstraint(
            "routing_policy IN ('cheapest', 'fastest', 'best_quality')",
            name="ck_teams_routing_policy",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    budget_inr: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        nullable=False,
        default=Decimal("1000.00"),
    )

    token_budget: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=1000000,
    )

    rpm: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=60,
    )

    routing_policy: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="cheapest",
    )

    blocked_topics: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    api_keys: Mapped[list["APIKey"]] = relationship(
        back_populates="team",
        lazy="raise",
    )