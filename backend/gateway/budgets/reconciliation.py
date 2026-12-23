from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select

from sqlalchemy.ext.asyncio import AsyncSession

from backend.shared.models import BudgetReservation


@dataclass(frozen=True)
class ReconciliationResult:

    processed: int

    retained_inr: Decimal

    retained_tokens: int


@dataclass(frozen=True)
class PendingBudgetSummary:

    reservations: int

    reserved_inr: Decimal

    reserved_tokens: int


class BudgetReconciler:
    """Detect expired reservations and retain uncertain charges."""

    def __init__(
        self,
        batch_size: int = 50,
    ):

        if (
            type(batch_size) is not int
            or batch_size < 1
            or batch_size > 500
        ):

            raise ValueError(
                "Batch size must be between 1 and 500"
            )

        self.batch_size = batch_size

    async def reconcile_expired(
        self,
        session: AsyncSession,
        *,
        team_id: UUID | None = None,
    ) -> ReconciliationResult:

        processed = 0

        retained_inr = Decimal("0")

        retained_tokens = 0

        async with session.begin():

            statement = (
                select(BudgetReservation)
                .where(
                    BudgetReservation.status
                    == "reserved",

                    BudgetReservation.expires_at
                    <= func.statement_timestamp(),
                )
                .order_by(
                    BudgetReservation.expires_at,
                    BudgetReservation.id,
                )
                .limit(self.batch_size)
                .with_for_update(
                    skip_locked=True
                )
                .execution_options(
                    populate_existing=True
                )
            )

            if team_id is not None:

                statement = statement.where(
                    BudgetReservation.team_id
                    == team_id
                )

            result = await session.execute(
                statement
            )

            reservations = result.scalars().all()

            for reservation in reservations:

                reservation.status = (
                    "pending_reconciliation"
                )

                processed += 1

                retained_inr += (
                    reservation.reserved_inr
                )

                retained_tokens += (
                    reservation.reserved_tokens
                )

            await session.flush()

        return ReconciliationResult(
            processed=processed,
            retained_inr=retained_inr,
            retained_tokens=retained_tokens,
        )

    async def pending_summary(
        self,
        session: AsyncSession,
        *,
        team_id: UUID | None = None,
    ) -> PendingBudgetSummary:

        async with session.begin():

            statement = select(
                func.count(
                    BudgetReservation.id
                ),

                func.coalesce(
                    func.sum(
                        BudgetReservation.reserved_inr
                    ),
                    0,
                ),

                func.coalesce(
                    func.sum(
                        BudgetReservation.reserved_tokens
                    ),
                    0,
                ),
            ).where(
                BudgetReservation.status
                == "pending_reconciliation"
            )

            if team_id is not None:

                statement = statement.where(
                    BudgetReservation.team_id
                    == team_id
                )

            result = await session.execute(
                statement
            )

            count, inr, tokens = result.one()

        return PendingBudgetSummary(
            reservations=int(count),
            reserved_inr=Decimal(inr),
            reserved_tokens=int(tokens),
        )


budget_reconciler = BudgetReconciler()