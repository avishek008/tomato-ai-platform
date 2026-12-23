from datetime import timedelta
from uuid import UUID, uuid4
from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.budgets.calculator import (
    budget_calculator,
)

from backend.gateway.budgets.exceptions import (
    BudgetUsageNotFoundError,
    InsufficientINRBudgetError,
    InsufficientTokenBudgetError,
    InvalidReservationStateError,
    InvalidUsageError,
    ReservationNotFoundError,
)

from backend.gateway.routing.metadata import (
    ProviderMetadata,
)

from backend.gateway.budgets.schemas import ActualUsage

from backend.shared.models import (
    APIKey,
    BudgetReservation,
    Team,
    TeamBudgetUsage,
)


class BudgetService:
    """Manage transactional provider budget reservations."""

    def __init__(
        self,
        reservation_ttl_seconds: int = 300,
    ):

        if reservation_ttl_seconds <= 0:
            raise ValueError(
                "Reservation TTL must be positive"
            )

        self.reservation_ttl_seconds = (
            reservation_ttl_seconds
        )

    @staticmethod
    async def _lock_team(
        session: AsyncSession,
        team_id: UUID,
    ) -> Team:

        statement = (
            select(Team)
            .where(Team.id == team_id)
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        result = await session.execute(statement)

        team = result.scalar_one_or_none()

        if team is None:
            raise BudgetUsageNotFoundError(
                "Team does not exist"
            )

        return team

    @staticmethod
    async def _lock_usage(
        session: AsyncSession,
        team_id: UUID,
    ) -> TeamBudgetUsage:

        statement = (
            select(TeamBudgetUsage)
            .where(
                TeamBudgetUsage.team_id == team_id
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        result = await session.execute(statement)

        usage = result.scalar_one_or_none()

        if usage is None:
            raise BudgetUsageNotFoundError(
                "Team budget usage record not found"
            )

        return usage

    async def reserve(
        self,
        session: AsyncSession,
        *,
        team_id: UUID,
        api_key_id: UUID,
        request_id: UUID,
        attempt_number: int,
        provider: ProviderMetadata,
        input_tokens: int,
        max_output_tokens: int,
    ) -> UUID:
        """Reserve INR and tokens before provider execution."""

        if (
            type(attempt_number) is not int
            or attempt_number <= 0
        ):
            raise InvalidUsageError(
                "Attempt number must be positive"
            )

        estimate = (
            budget_calculator.calculate_reservation(
                provider=provider,
                input_tokens=input_tokens,
                max_output_tokens=max_output_tokens,
            )
        )

        reservation_id = uuid4()

        async with session.begin():

            team = await self._lock_team(
                session,
                team_id,
            )

            if not team.is_active:
                raise InvalidReservationStateError(
                    "Team is inactive"
                )

            key_statement = (
                select(APIKey.id)
                .where(
                    APIKey.id == api_key_id,
                    APIKey.team_id == team_id,
                    APIKey.is_active.is_(True),
                )
                .with_for_update(read=True)
            )

            key_result = await session.execute(
                key_statement
            )

            if key_result.scalar_one_or_none() is None:
                raise InvalidReservationStateError(
                    "API key is inactive or invalid"
                )

            usage = await self._lock_usage(
                session,
                team_id,
            )

            existing_statement = (
                select(BudgetReservation.id)
                .where(
                    BudgetReservation.request_id
                    == request_id,

                    BudgetReservation.attempt_number
                    == attempt_number,
                )
            )

            existing_result = await session.execute(
                existing_statement
            )

            if existing_result.scalar_one_or_none():
                raise InvalidReservationStateError(
                    "Provider attempt already reserved"
                )

            available = (
                budget_calculator.calculate_available_budget(
                    budget_inr=team.budget_inr,
                    token_budget=team.token_budget,
                    spent_inr=usage.spent_inr,
                    reserved_inr=usage.reserved_inr,
                    used_tokens=usage.used_tokens,
                    reserved_tokens=usage.reserved_tokens,
                )
            )

            if (
                available.available_inr <= 0
                or available.available_inr
                < estimate.estimated_cost_inr
            ):
                raise InsufficientINRBudgetError(
                    "Team INR budget exceeded"
                )

            if (
                available.available_tokens
                < estimate.total_tokens
            ):
                raise InsufficientTokenBudgetError(
                    "Team token budget exceeded"
                )

            usage.reserved_inr += (
                estimate.estimated_cost_inr
            )

            usage.reserved_tokens += (
                estimate.total_tokens
            )

            database_time = await session.scalar(
                select(func.clock_timestamp())
            )

            reservation = BudgetReservation(
                id=reservation_id,
                request_id=request_id,
                attempt_number=attempt_number,
                team_id=team_id,
                api_key_id=api_key_id,
                provider=provider.name,
                model=provider.model,
                input_cost_per_million=(
                    provider.input_cost_per_million
                ),
                output_cost_per_million=(
                    provider.output_cost_per_million
                ),
                reserved_inr=(
                    estimate.estimated_cost_inr
                ),
                reserved_tokens=estimate.total_tokens,
                status="reserved",
                expires_at=(
                    database_time
                    + timedelta(
                        seconds=self.reservation_ttl_seconds
                    )
                ),
            )

            session.add(reservation)

            await session.flush()

        return reservation_id

    @staticmethod
    async def _lock_reservation(
        session: AsyncSession,
        reservation_id: UUID,
        team_id: UUID,
    ) -> BudgetReservation:

        statement = (
            select(BudgetReservation)
            .where(
                BudgetReservation.id == reservation_id,
                BudgetReservation.team_id == team_id,
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        result = await session.execute(statement)

        reservation = result.scalar_one_or_none()

        if reservation is None:
            raise ReservationNotFoundError(
                "Budget reservation not found"
            )

        return reservation

    @staticmethod
    def _remove_reserved_balance(
        usage: TeamBudgetUsage,
        reservation: BudgetReservation,
    ) -> None:

        if (
            usage.reserved_inr
            < reservation.reserved_inr
        ):
            raise InvalidReservationStateError(
                "Reserved INR balance is inconsistent"
            )

        if (
            usage.reserved_tokens
            < reservation.reserved_tokens
        ):
            raise InvalidReservationStateError(
                "Reserved token balance is inconsistent"
            )

        usage.reserved_inr -= (
            reservation.reserved_inr
        )

        usage.reserved_tokens -= (
            reservation.reserved_tokens
        )

    async def settle(
        self,
        session: AsyncSession,
        *,
        team_id: UUID,
        reservation_id: UUID,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> ActualUsage:
        """Settle a reservation using provider-reported usage."""

        async with session.begin():

            await self._lock_team(
                session,
                team_id,
            )

            usage = await self._lock_usage(
                session,
                team_id,
            )

            reservation = await self._lock_reservation(
                session,
                reservation_id,
                team_id,
            )

            if reservation.status == "released":
                raise InvalidReservationStateError(
                    "Released reservation cannot be settled"
                )

            provider_snapshot = ProviderMetadata(
                name=reservation.provider,
                model=reservation.model,
                input_cost_per_million=(
                    reservation.input_cost_per_million
                ),
                output_cost_per_million=(
                    reservation.output_cost_per_million
                ),
                latency_ms=0.0,
                quality_score=0.0,
            )

            actual = (
                budget_calculator.calculate_actual_usage(
                    provider=provider_snapshot,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                )
            )

            if reservation.status == "settled":

                if (
                    reservation.prompt_tokens
                    != actual.prompt_tokens

                    or reservation.completion_tokens
                    != actual.completion_tokens

                    or reservation.total_tokens
                    != actual.total_tokens

                    or reservation.actual_inr
                    != actual.actual_cost_inr
                ):
                    raise InvalidReservationStateError(
                        "Conflicting settlement usage"
                    )

                return actual

            if reservation.status not in (
                "reserved",
                "pending_reconciliation",
            ):
                raise InvalidReservationStateError(
                    "Reservation cannot be settled"
                )

            self._remove_reserved_balance(
                usage,
                reservation,
            )

            usage.spent_inr += actual.actual_cost_inr

            usage.used_tokens += actual.total_tokens

            reservation.actual_inr = (
                actual.actual_cost_inr
            )

            reservation.prompt_tokens = (
                actual.prompt_tokens
            )

            reservation.completion_tokens = (
                actual.completion_tokens
            )

            reservation.total_tokens = (
                actual.total_tokens
            )

            reservation.status = "settled"

            reservation.settled_at = (
                func.clock_timestamp()
            )

            await session.flush()

        return actual  

    async def release(
        self,
        session: AsyncSession,
        *,
        team_id: UUID,
        reservation_id: UUID,
    ) -> None:
        """Release a reservation after confirming no charge."""

        async with session.begin():

            await self._lock_team(
                session,
                team_id,
            )

            usage = await self._lock_usage(
                session,
                team_id,
            )

            reservation = await self._lock_reservation(
                session,
                reservation_id,
                team_id,
            )

            if reservation.status == "released":
                return

            if reservation.status == "settled":
                raise InvalidReservationStateError(
                    "Settled reservation cannot be released"
                )

            if reservation.status not in (
                "reserved",
                "pending_reconciliation",
            ):
                raise InvalidReservationStateError(
                    "Reservation cannot be released"
                )

            self._remove_reserved_balance(
                usage,
                reservation,
            )

            reservation.status = "released"

            reservation.actual_inr = Decimal("0")

            reservation.prompt_tokens = 0
            reservation.completion_tokens = 0
            reservation.total_tokens = 0

            reservation.settled_at = (
                func.clock_timestamp()
            )

            await session.flush()

    async def mark_pending_reconciliation(
        self,
        session: AsyncSession,
        *,
        team_id: UUID,
        reservation_id: UUID,
    ) -> None:
        """Retain a reservation with an uncertain billing outcome."""

        async with session.begin():

            await self._lock_team(
                session,
                team_id,
            )

            reservation = await self._lock_reservation(
                session,
                reservation_id,
                team_id,
            )

            if reservation.status == (
                "pending_reconciliation"
            ):
                return

            if reservation.status != "reserved":
                raise InvalidReservationStateError(
                    "Only active reservations can become pending"
                )

            reservation.status = (
                "pending_reconciliation"
            )

            await session.flush()        


budget_service = BudgetService()