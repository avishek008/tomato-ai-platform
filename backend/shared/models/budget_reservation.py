import uuid

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)

from sqlalchemy.dialects.postgresql import UUID

from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.models.base import Base


class BudgetReservation(Base):
    """Budget reservation and actual usage for a provider attempt."""

    __tablename__ = "budget_reservations"

    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id", "api_key_id"],
            ["api_keys.team_id", "api_keys.id"],
            name="fk_reservations_team_api_key",
            ondelete="RESTRICT",
        ),

        UniqueConstraint(
            "request_id",
            "attempt_number",
            name="uq_reservations_request_attempt",
        ),

        CheckConstraint(
            "attempt_number > 0",
            name="ck_reservations_attempt_positive",
        ),

        CheckConstraint(
            "reserved_inr >= 0 AND reserved_inr <> 'NaN'::numeric",
            name="ck_reservations_reserved_inr",
        ),

        CheckConstraint(
            "reserved_tokens >= 0",
            name="ck_reservations_reserved_tokens",
        ),

        CheckConstraint(
            """
            actual_inr IS NULL OR (
                actual_inr >= 0
                AND actual_inr <> 'NaN'::numeric
            )
            """,
            name="ck_reservations_actual_inr",
        ),

        CheckConstraint(
            "prompt_tokens IS NULL OR prompt_tokens >= 0",
            name="ck_reservations_prompt_tokens",
        ),

        CheckConstraint(
            "completion_tokens IS NULL OR completion_tokens >= 0",
            name="ck_reservations_completion_tokens",
        ),

        CheckConstraint(
            "total_tokens IS NULL OR total_tokens >= 0",
            name="ck_reservations_total_tokens",
        ),

        CheckConstraint(
            """
            input_cost_per_million >= 0
            AND input_cost_per_million <> 'NaN'::numeric
            """,
            name="ck_reservations_input_price",
        ),

        CheckConstraint(
            """
            output_cost_per_million >= 0
            AND output_cost_per_million <> 'NaN'::numeric
            """,
            name="ck_reservations_output_price",
        ),

        CheckConstraint(
            """
            status IN (
                'reserved',
                'settled',
                'released',
                'pending_reconciliation'
            )
            """,
            name="ck_reservations_status",
        ),

        CheckConstraint(
            """
            status <> 'settled' OR (
                actual_inr IS NOT NULL
                AND prompt_tokens IS NOT NULL
                AND completion_tokens IS NOT NULL
                AND total_tokens IS NOT NULL
            )
            """,
            name="ck_reservations_settled_usage",
        ),

        CheckConstraint(
            """
            (
                status IN ('settled', 'released')
                AND settled_at IS NOT NULL
            )
            OR
            (
                status IN (
                    'reserved',
                    'pending_reconciliation'
                )
                AND settled_at IS NULL
            )
            """,
            name="ck_reservations_settlement_time",
        ),

        CheckConstraint(
            "expires_at > created_at",
            name="ck_reservations_expiration",
        ),

        Index(
            "ix_reservations_team_created",
            "team_id",
            "created_at",
        ),

        Index(
            "ix_reservations_api_key_created",
            "api_key_id",
            "created_at",
        ),

        Index(
            "ix_reservations_status_expiry",
            "status",
            "expires_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    attempt_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "teams.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    api_key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    model: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    input_cost_per_million: Mapped[Decimal] = mapped_column(
        Numeric(24, 12),
        nullable=False,
    )

    output_cost_per_million: Mapped[Decimal] = mapped_column(
        Numeric(24, 12),
        nullable=False,
    )

    reserved_inr: Mapped[Decimal] = mapped_column(
        Numeric(24, 12),
        nullable=False,
    )

    reserved_tokens: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    actual_inr: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 12),
        nullable=True,
    )

    prompt_tokens: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    completion_tokens: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    total_tokens: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="reserved",
        server_default=text("'reserved'"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    settled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )