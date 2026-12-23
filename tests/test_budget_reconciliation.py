from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from sqlalchemy import (
    func,
    insert,
    select,
    update,
)

from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.budgets.reconciliation import (
    BudgetReconciler,
)

from backend.gateway.budgets.service import (
    budget_service,
)

from backend.shared.models import (
    BudgetReservation,
    TeamBudgetUsage,
)


@pytest.fixture
async def reconciliation_session(
    db_connection,
):

    async with AsyncSession(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as session:

        yield session


@pytest.fixture
async def team_context(
    authenticated_client,
    db_connection,
):

    response = await authenticated_client.post(
        "/v1/chat/completions",
        json={
            "model": "auto",
            "messages": [
                {
                    "role": "user",
                    "content": "Reconciliation test",
                }
            ],
            "max_tokens": 10,
        },
    )

    assert response.status_code == 200

    request_id = UUID(
        response.headers["X-Tomato-Request-ID"]
    )

    statement = select(
        BudgetReservation.team_id,
        BudgetReservation.api_key_id,
        BudgetReservation.id,
    ).where(
        BudgetReservation.request_id == request_id
    )

    result = await db_connection.execute(
        statement
    )

    return result.mappings().one()


async def create_reservation(
    connection,
    context,
    *,
    expired=True,
):

    database_time = await connection.scalar(
        select(func.clock_timestamp())
    )

    created_at = database_time - timedelta(
        minutes=10
    )

    if expired:

        expires_at = database_time - timedelta(
            minutes=5
        )

    else:

        expires_at = database_time + timedelta(
            minutes=5
        )

    reservation_id = uuid4()

    statement = insert(
        BudgetReservation
    ).values(
        id=reservation_id,
        request_id=uuid4(),
        attempt_number=1,
        team_id=context["team_id"],
        api_key_id=context["api_key_id"],
        provider="mock-primary",
        model="mock-model",
        input_cost_per_million=Decimal("10"),
        output_cost_per_million=Decimal("30"),
        reserved_inr=Decimal("0.025"),
        reserved_tokens=1500,
        status="reserved",
        created_at=created_at,
        expires_at=expires_at,
    )

    await connection.execute(statement)

    await connection.execute(
        update(TeamBudgetUsage)
        .where(
            TeamBudgetUsage.team_id
            == context["team_id"]
        )
        .values(
            reserved_inr=(
                TeamBudgetUsage.reserved_inr
                + Decimal("0.025")
            ),
            reserved_tokens=(
                TeamBudgetUsage.reserved_tokens
                + 1500
            ),
        )
    )

    return reservation_id


async def get_status(
    connection,
    reservation_id,
):

    return await connection.scalar(
        select(
            BudgetReservation.status
        ).where(
            BudgetReservation.id == reservation_id
        )
    )


async def get_usage(
    connection,
    team_id,
):

    result = await connection.execute(
        select(
            TeamBudgetUsage.__table__
        ).where(
            TeamBudgetUsage.team_id == team_id
        )
    )

    return result.mappings().one()


def test_default_batch_size():

    reconciler = BudgetReconciler()

    assert reconciler.batch_size == 50


@pytest.mark.parametrize(
    "value",
    [0, -1, 501, True, 1.5],
)
def test_invalid_batch_size(value):

    with pytest.raises(ValueError):

        BudgetReconciler(
            batch_size=value
        )


@pytest.mark.anyio
async def test_no_expired_reservations(
    reconciliation_session,
    team_context,
):

    result = await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert result.processed == 0

    assert result.retained_inr == Decimal("0")

    assert result.retained_tokens == 0


@pytest.mark.anyio
async def test_expired_reservation_becomes_pending(
    db_connection,
    reconciliation_session,
    team_context,
):

    reservation_id = await create_reservation(
        db_connection,
        team_context,
    )

    result = await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert result.processed == 1

    assert result.retained_inr == Decimal("0.025")

    assert result.retained_tokens == 1500

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "pending_reconciliation"


@pytest.mark.anyio
async def test_active_reservation_untouched(
    db_connection,
    reconciliation_session,
    team_context,
):

    reservation_id = await create_reservation(
        db_connection,
        team_context,
        expired=False,
    )

    result = await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert result.processed == 0

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "reserved"


@pytest.mark.anyio
async def test_reconciliation_preserves_balances(
    db_connection,
    reconciliation_session,
    team_context,
):

    await create_reservation(
        db_connection,
        team_context,
    )

    before = await get_usage(
        db_connection,
        team_context["team_id"],
    )

    await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    after = await get_usage(
        db_connection,
        team_context["team_id"],
    )

    assert before["spent_inr"] == after["spent_inr"]

    assert before["reserved_inr"] == after["reserved_inr"]

    assert before["used_tokens"] == after["used_tokens"]

    assert (
        before["reserved_tokens"]
        == after["reserved_tokens"]
    )


@pytest.mark.anyio
async def test_reconciliation_idempotent(
    db_connection,
    reconciliation_session,
    team_context,
):

    await create_reservation(
        db_connection,
        team_context,
    )

    reconciler = BudgetReconciler()

    first = await reconciler.reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    second = await reconciler.reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert first.processed == 1

    assert second.processed == 0


@pytest.mark.anyio
async def test_batch_size_enforced(
    db_connection,
    reconciliation_session,
    team_context,
):

    for _ in range(5):

        await create_reservation(
            db_connection,
            team_context,
        )

    reconciler = BudgetReconciler(
        batch_size=2
    )

    results = []

    for _ in range(4):

        result = await reconciler.reconcile_expired(
            reconciliation_session,
            team_id=team_context["team_id"],
        )

        results.append(result.processed)

    assert results == [2, 2, 1, 0]


@pytest.mark.anyio
async def test_pending_summary(
    db_connection,
    reconciliation_session,
    team_context,
):

    for _ in range(3):

        await create_reservation(
            db_connection,
            team_context,
        )

    reconciler = BudgetReconciler()

    await reconciler.reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    summary = await reconciler.pending_summary(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert summary.reservations == 3

    assert summary.reserved_inr == Decimal("0.075")

    assert summary.reserved_tokens == 4500


@pytest.mark.anyio
async def test_settled_reservation_untouched(
    db_connection,
    reconciliation_session,
    team_context,
):

    await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    assert await get_status(
        db_connection,
        team_context["id"],
    ) == "settled"


@pytest.mark.anyio
async def test_pending_can_be_released(
    db_connection,
    reconciliation_session,
    team_context,
):

    reservation_id = await create_reservation(
        db_connection,
        team_context,
    )

    await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    await budget_service.release(
        reconciliation_session,
        team_id=team_context["team_id"],
        reservation_id=reservation_id,
    )

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "released"

    usage = await get_usage(
        db_connection,
        team_context["team_id"],
    )

    assert usage["reserved_inr"] == Decimal("0")

    assert usage["reserved_tokens"] == 0


@pytest.mark.anyio
async def test_pending_can_be_settled(
    db_connection,
    reconciliation_session,
    team_context,
):

    reservation_id = await create_reservation(
        db_connection,
        team_context,
    )

    await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=team_context["team_id"],
    )

    actual = await budget_service.settle(
        reconciliation_session,
        team_id=team_context["team_id"],
        reservation_id=reservation_id,
        prompt_tokens=1000,
        completion_tokens=100,
        total_tokens=1100,
    )

    assert actual.actual_cost_inr == Decimal(
        "0.013"
    )

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "settled"

    usage = await get_usage(
        db_connection,
        team_context["team_id"],
    )

    assert usage["reserved_inr"] == Decimal("0")

    assert usage["reserved_tokens"] == 0


@pytest.mark.anyio
async def test_team_isolation(
    db_connection,
    reconciliation_session,
    team_context,
):

    reservation_id = await create_reservation(
        db_connection,
        team_context,
    )

    result = await BudgetReconciler().reconcile_expired(
        reconciliation_session,
        team_id=uuid4(),
    )

    assert result.processed == 0

    assert await get_status(
        db_connection,
        reservation_id,
    ) == "reserved"