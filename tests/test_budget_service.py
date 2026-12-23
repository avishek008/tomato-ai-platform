from decimal import Decimal
from uuid import uuid4

import pytest

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.budgets.exceptions import (
    InsufficientINRBudgetError,
    InsufficientTokenBudgetError,
    InvalidReservationStateError,
    InvalidUsageError,
    ReservationNotFoundError,
)

from backend.gateway.budgets.service import (
    budget_service,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
)

from backend.shared.models import (
    APIKey,
    BudgetReservation,
    Team,
    TeamBudgetUsage,
)


pytestmark = pytest.mark.anyio


PRIMARY = PROVIDER_METADATA["mock-primary"]


@pytest.fixture
async def budget_session(db_connection):

    async with AsyncSession(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as session:

        yield session


async def create_team(
    connection,
    budget="500",
    tokens=1000000,
):

    team_id = uuid4()
    api_key_id = uuid4()

    await connection.execute(
        insert(Team).values(
            id=team_id,
            name=f"service-test-{uuid4().hex[:10]}",
            budget_inr=Decimal(budget),
            token_budget=tokens,
            rpm=60,
            routing_policy="cheapest",
            blocked_topics=[],
            is_active=True,
        )
    )

    await connection.execute(
        insert(APIKey).values(
            id=api_key_id,
            team_id=team_id,
            name="Service Test Key",
            key_prefix="tm_test",
            key_hash=uuid4().hex + uuid4().hex,
            is_active=True,
        )
    )

    return team_id, api_key_id


async def reserve(
    session,
    team_id,
    api_key_id,
    request_id=None,
    attempt_number=1,
):

    return await budget_service.reserve(
        session,
        team_id=team_id,
        api_key_id=api_key_id,
        request_id=request_id or uuid4(),
        attempt_number=attempt_number,
        provider=PRIMARY,
        input_tokens=1000,
        max_output_tokens=500,
    )


async def get_usage(connection, team_id):

    result = await connection.execute(
        select(
            TeamBudgetUsage.spent_inr,
            TeamBudgetUsage.reserved_inr,
            TeamBudgetUsage.used_tokens,
            TeamBudgetUsage.reserved_tokens,
        )
        .where(
            TeamBudgetUsage.team_id == team_id
        )
    )

    return result.one()


async def get_status(connection, reservation_id):

    result = await connection.execute(
        select(BudgetReservation.status)
        .where(
            BudgetReservation.id == reservation_id
        )
    )

    return result.scalar_one()


async def settle(
    session,
    team_id,
    reservation_id,
):

    return await budget_service.settle(
        session,
        team_id=team_id,
        reservation_id=reservation_id,
        prompt_tokens=1000,
        completion_tokens=100,
        total_tokens=1100,
    )


async def test_successful_reservation(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert reservation_id is not None

    assert usage.reserved_inr == Decimal("0.025")
    assert usage.reserved_tokens == 1500
    assert usage.spent_inr == Decimal("0")
    assert usage.used_tokens == 0

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "reserved"


async def test_insufficient_inr(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection,
        budget="0.01",
    )

    with pytest.raises(InsufficientINRBudgetError):

        await reserve(
            budget_session,
            team_id,
            key_id,
        )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0


async def test_insufficient_tokens(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection,
        tokens=100,
    )

    with pytest.raises(InsufficientTokenBudgetError):

        await reserve(
            budget_session,
            team_id,
            key_id,
        )


async def test_zero_budget(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection,
        budget="0",
    )

    with pytest.raises(InsufficientINRBudgetError):

        await reserve(
            budget_session,
            team_id,
            key_id,
        )


async def test_exact_budget_boundary(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection,
        budget="0.025",
        tokens=1500,
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    assert reservation_id is not None

    with pytest.raises(InsufficientINRBudgetError):

        await reserve(
            budget_session,
            team_id,
            key_id,
        )


async def test_successful_settlement(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    actual = await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert actual.actual_cost_inr == Decimal("0.013")

    assert usage.spent_inr == Decimal("0.013")
    assert usage.used_tokens == 1100

    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "settled"


async def test_idempotent_settlement(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.spent_inr == Decimal("0.013")
    assert usage.used_tokens == 1100

    assert usage.reserved_inr == Decimal("0")


async def test_conflicting_settlement_rejected(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    with pytest.raises(InvalidReservationStateError):

        await budget_service.settle(
            budget_session,
            team_id=team_id,
            reservation_id=reservation_id,
            prompt_tokens=1000,
            completion_tokens=200,
            total_tokens=1200,
        )


async def test_reservation_release(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await budget_service.release(
        budget_session,
        team_id=team_id,
        reservation_id=reservation_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.spent_inr == Decimal("0")
    assert usage.used_tokens == 0
    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "released"


async def test_idempotent_release(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    for _ in range(2):

        await budget_service.release(
            budget_session,
            team_id=team_id,
            reservation_id=reservation_id,
        )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0


async def test_released_reservation_cannot_settle(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await budget_service.release(
        budget_session,
        team_id=team_id,
        reservation_id=reservation_id,
    )

    with pytest.raises(InvalidReservationStateError):

        await settle(
            budget_session,
            team_id,
            reservation_id,
        )


async def test_settled_reservation_cannot_release(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    with pytest.raises(InvalidReservationStateError):

        await budget_service.release(
            budget_session,
            team_id=team_id,
            reservation_id=reservation_id,
        )


async def test_pending_reconciliation_retains_budget(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await budget_service.mark_pending_reconciliation(
        budget_session,
        team_id=team_id,
        reservation_id=reservation_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.reserved_inr == Decimal("0.025")
    assert usage.reserved_tokens == 1500

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "pending_reconciliation"


async def test_pending_reservation_can_settle(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    await budget_service.mark_pending_reconciliation(
        budget_session,
        team_id=team_id,
        reservation_id=reservation_id,
    )

    await settle(
        budget_session,
        team_id,
        reservation_id,
    )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.spent_inr == Decimal("0.013")
    assert usage.reserved_inr == Decimal("0")
    assert usage.used_tokens == 1100


async def test_duplicate_attempt_rejected(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    request_id = uuid4()

    await reserve(
        budget_session,
        team_id,
        key_id,
        request_id=request_id,
    )

    with pytest.raises(InvalidReservationStateError):

        await reserve(
            budget_session,
            team_id,
            key_id,
            request_id=request_id,
        )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.reserved_inr == Decimal("0.025")
    assert usage.reserved_tokens == 1500


async def test_invalid_usage_preserves_reservation(
    db_connection,
    budget_session,
):

    team_id, key_id = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        team_id,
        key_id,
    )

    with pytest.raises(InvalidUsageError):

        await budget_service.settle(
            budget_session,
            team_id=team_id,
            reservation_id=reservation_id,
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=200,
        )

    usage = await get_usage(
        db_connection,
        team_id,
    )

    assert usage.reserved_inr == Decimal("0.025")
    assert usage.reserved_tokens == 1500


async def test_cross_team_settlement_rejected(
    db_connection,
    budget_session,
):

    first_team, first_key = await create_team(
        db_connection
    )

    second_team, _ = await create_team(
        db_connection
    )

    reservation_id = await reserve(
        budget_session,
        first_team,
        first_key,
    )

    with pytest.raises(ReservationNotFoundError):

        await settle(
            budget_session,
            second_team,
            reservation_id,
        )