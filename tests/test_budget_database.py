from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError

from backend.shared.models import (
    APIKey,
    BudgetReservation,
    Team,
    TeamBudgetUsage,
)


pytestmark = pytest.mark.anyio


async def create_test_team(connection):
    """Create a temporary team and API key."""

    team_id = uuid4()
    api_key_id = uuid4()

    await connection.execute(
        insert(Team).values(
            id=team_id,
            name=f"budget-test-{uuid4().hex[:12]}",
            budget_inr=Decimal("500"),
            token_budget=1000000,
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
            name="Budget Test Key",
            key_prefix="tm_test",
            key_hash=uuid4().hex + uuid4().hex,
            is_active=True,
        )
    )

    return team_id, api_key_id


def reservation_values(team_id, api_key_id):
    """Generate valid reservation data for testing."""

    return {
        "id": uuid4(),
        "request_id": uuid4(),
        "attempt_number": 1,
        "team_id": team_id,
        "api_key_id": api_key_id,
        "provider": "mock-primary",
        "model": "mock-model",
        "input_cost_per_million": Decimal("10"),
        "output_cost_per_million": Decimal("30"),
        "reserved_inr": Decimal("0.025"),
        "reserved_tokens": 1000,
        "status": "reserved",
        "expires_at": (
            datetime.now(timezone.utc)
            + timedelta(minutes=5)
        ),
    }


async def test_budget_created_automatically(db_connection):

    team_id, _ = await create_test_team(db_connection)

    result = await db_connection.execute(
        select(TeamBudgetUsage.team_id)
        .where(TeamBudgetUsage.team_id == team_id)
    )

    assert result.scalar_one() == team_id


async def test_budget_default_balances(db_connection):

    team_id, _ = await create_test_team(db_connection)

    result = await db_connection.execute(
        select(
            TeamBudgetUsage.spent_inr,
            TeamBudgetUsage.reserved_inr,
            TeamBudgetUsage.used_tokens,
            TeamBudgetUsage.reserved_tokens,
        )
        .where(TeamBudgetUsage.team_id == team_id)
    )

    usage = result.one()

    assert usage.spent_inr == Decimal("0")
    assert usage.reserved_inr == Decimal("0")
    assert usage.used_tokens == 0
    assert usage.reserved_tokens == 0


async def test_duplicate_budget_rejected(db_connection):

    team_id, _ = await create_test_team(db_connection)

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                text(
                    """
                    INSERT INTO team_budget_usage (team_id)
                    VALUES (:team_id)
                    """
                ),
                {"team_id": team_id},
            )

    assert error.value.orig.sqlstate == "23505"


@pytest.mark.parametrize(
    "field,value",
    [
        ("spent_inr", Decimal("-1")),
        ("reserved_inr", Decimal("-1")),
        ("used_tokens", -1),
        ("reserved_tokens", -1),
    ],
)
async def test_negative_usage_rejected(
    db_connection,
    field,
    value,
):

    team_id, _ = await create_test_team(db_connection)

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                update(TeamBudgetUsage)
                .where(
                    TeamBudgetUsage.team_id == team_id
                )
                .values({field: value})
            )

    assert error.value.orig.sqlstate == "23514"


async def test_valid_reservation_created(db_connection):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    await db_connection.execute(
        insert(BudgetReservation).values(**values)
    )

    result = await db_connection.execute(
        select(
            BudgetReservation.status,
            BudgetReservation.reserved_inr,
            BudgetReservation.reserved_tokens,
            BudgetReservation.actual_inr,
        )
        .where(
            BudgetReservation.id == values["id"]
        )
    )

    reservation = result.one()

    assert reservation.status == "reserved"
    assert reservation.reserved_inr == Decimal("0.025")
    assert reservation.reserved_tokens == 1000
    assert reservation.actual_inr is None


async def test_duplicate_provider_attempt_rejected(
    db_connection,
):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    await db_connection.execute(
        insert(BudgetReservation).values(**values)
    )

    duplicate = {
        **values,
        "id": uuid4(),
    }

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                insert(BudgetReservation)
                .values(**duplicate)
            )

    assert error.value.orig.sqlstate == "23505"


async def test_multiple_provider_attempts_allowed(
    db_connection,
):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    first = reservation_values(
        team_id,
        api_key_id,
    )

    second = {
        **first,
        "id": uuid4(),
        "attempt_number": 2,
        "provider": "mock-secondary",
        "model": "mock-backup-model",
        "input_cost_per_million": Decimal("20"),
        "output_cost_per_million": Decimal("50"),
    }

    await db_connection.execute(
        insert(BudgetReservation).values(**first)
    )

    await db_connection.execute(
        insert(BudgetReservation).values(**second)
    )

    result = await db_connection.execute(
        select(BudgetReservation.attempt_number)
        .where(
            BudgetReservation.request_id
            == first["request_id"]
        )
        .order_by(BudgetReservation.attempt_number)
    )

    assert result.scalars().all() == [1, 2]


async def test_cross_team_api_key_rejected(
    db_connection,
):

    first_team_id, _ = await create_test_team(
        db_connection
    )

    _, second_api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        first_team_id,
        second_api_key_id,
    )

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                insert(BudgetReservation)
                .values(**values)
            )

    assert error.value.orig.sqlstate == "23503"


async def test_invalid_reservation_status_rejected(
    db_connection,
):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    values["status"] = "invalid"

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                insert(BudgetReservation)
                .values(**values)
            )

    assert error.value.orig.sqlstate == "23514"


async def test_invalid_expiration_rejected(
    db_connection,
):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    values["expires_at"] = (
        datetime.now(timezone.utc)
        - timedelta(minutes=5)
    )

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                insert(BudgetReservation)
                .values(**values)
            )

    assert error.value.orig.sqlstate == "23514"


async def test_incomplete_settlement_rejected(
    db_connection,
):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    values["status"] = "settled"

    values["settled_at"] = datetime.now(
        timezone.utc
    )

    with pytest.raises(IntegrityError) as error:

        async with db_connection.begin_nested():

            await db_connection.execute(
                insert(BudgetReservation)
                .values(**values)
            )

    assert error.value.orig.sqlstate == "23514"


async def test_valid_settlement(db_connection):

    team_id, api_key_id = await create_test_team(
        db_connection
    )

    values = reservation_values(
        team_id,
        api_key_id,
    )

    await db_connection.execute(
        insert(BudgetReservation).values(**values)
    )

    await db_connection.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.id == values["id"]
        )
        .values(
            status="settled",
            actual_inr=Decimal("0.0025"),
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            settled_at=datetime.now(timezone.utc),
        )
    )

    result = await db_connection.execute(
        select(
            BudgetReservation.status,
            BudgetReservation.actual_inr,
            BudgetReservation.total_tokens,
        )
        .where(
            BudgetReservation.id == values["id"]
        )
    )

    settled = result.one()

    assert settled.status == "settled"
    assert settled.actual_inr == Decimal("0.0025")
    assert settled.total_tokens == 150


async def test_budget_usage_permissions(db_connection):

    result = await db_connection.execute(
        text(
            """
            SELECT
                has_table_privilege(
                    current_user,
                    'team_budget_usage',
                    'SELECT'
                ) AS can_read,

                has_column_privilege(
                    current_user,
                    'team_budget_usage',
                    'spent_inr',
                    'UPDATE'
                ) AS can_update,

                has_table_privilege(
                    current_user,
                    'team_budget_usage',
                    'DELETE'
                ) AS can_delete
            """
        )
    )

    permissions = result.one()

    assert permissions.can_read is True
    assert permissions.can_update is True
    assert permissions.can_delete is False


async def test_reservation_permissions(db_connection):

    result = await db_connection.execute(
        text(
            """
            SELECT
                has_table_privilege(
                    current_user,
                    'budget_reservations',
                    'INSERT'
                ) AS can_insert,

                has_column_privilege(
                    current_user,
                    'budget_reservations',
                    'actual_inr',
                    'UPDATE'
                ) AS can_settle,

                has_column_privilege(
                    current_user,
                    'budget_reservations',
                    'team_id',
                    'UPDATE'
                ) AS can_change_team,

                has_column_privilege(
                    current_user,
                    'budget_reservations',
                    'input_cost_per_million',
                    'UPDATE'
                ) AS can_change_price,

                has_table_privilege(
                    current_user,
                    'budget_reservations',
                    'DELETE'
                ) AS can_delete
            """
        )
    )

    permissions = result.one()

    assert permissions.can_insert is True
    assert permissions.can_settle is True

    assert permissions.can_change_team is False
    assert permissions.can_change_price is False
    assert permissions.can_delete is False