import asyncio
import os

from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from sqlalchemy import func, insert, select, text

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    create_async_engine,
)

from backend.gateway.budgets.exceptions import (
    InsufficientINRBudgetError,
    InsufficientTokenBudgetError,
)

from backend.gateway.budgets.service import (
    budget_service,
)

from backend.gateway.routing.metadata import (
    PROVIDER_METADATA,
)

from backend.shared.config import get_settings

from backend.shared.models import (
    APIKey,
    BudgetReservation,
    Team,
    TeamBudgetUsage,
)


TEST_DATABASE = "tomato_ai_concurrency_test"

PRIMARY = PROVIDER_METADATA["mock-primary"]


pytestmark = [
    pytest.mark.anyio,

    pytest.mark.skipif(
        os.getenv("RUN_CONCURRENCY_TESTS") != "1",
        reason="Dedicated concurrency database required",
    ),
]


@pytest.fixture
async def concurrency_engine():

    settings = get_settings()

    test_url = settings.database_url.set(
        database=TEST_DATABASE,
    )

    if test_url.database != TEST_DATABASE:
        raise RuntimeError(
            "Unexpected concurrency database"
        )

    if test_url.host not in ("127.0.0.1", "localhost"):
        raise RuntimeError(
            "Concurrency tests require local PostgreSQL"
        )

    engine = create_async_engine(
        test_url,
        pool_size=20,
        max_overflow=0,
        pool_timeout=15,
        pool_pre_ping=True,
        echo=False,
        hide_parameters=True,
    )

    try:
        async with engine.connect() as connection:

            database_name = await connection.scalar(
                text("SELECT current_database()")
            )

            if database_name != TEST_DATABASE:
                raise RuntimeError(
                    "Refusing to use unexpected database"
                )

        yield engine

    finally:
        await engine.dispose()

async def create_test_team(
    engine,
    *,
    budget_inr: str,
    token_budget: int,
):

    team_id = uuid4()

    api_key_id = uuid4()

    async with engine.begin() as connection:

        await connection.execute(
            insert(Team).values(
                id=team_id,
                name=(
                    f"concurrency-test-"
                    f"{uuid4().hex[:12]}"
                ),
                budget_inr=Decimal(budget_inr),
                token_budget=token_budget,
                rpm=100,
                routing_policy="cheapest",
                blocked_topics=[],
                is_active=True,
            )
        )

        await connection.execute(
            insert(APIKey).values(
                id=api_key_id,
                team_id=team_id,
                name="Concurrency Test Key",
                key_prefix="tm_test",
                key_hash=(
                    uuid4().hex
                    + uuid4().hex
                ),
                is_active=True,
            )
        )

    return team_id, api_key_id

async def get_usage(engine, team_id):

    async with engine.connect() as connection:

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


async def get_reservation_count(engine, team_id):

    async with engine.connect() as connection:

        return await connection.scalar(
            select(func.count())
            .select_from(BudgetReservation)
            .where(
                BudgetReservation.team_id == team_id
            )
        )


async def get_reservation_status(
    engine,
    reservation_id,
):

    async with engine.connect() as connection:

        return await connection.scalar(
            select(BudgetReservation.status)
            .where(
                BudgetReservation.id == reservation_id
            )
        )


async def create_reservation(
    session,
    team_id,
    api_key_id,
):

    return await budget_service.reserve(
        session,
        team_id=team_id,
        api_key_id=api_key_id,
        request_id=uuid4(),
        attempt_number=1,
        provider=PRIMARY,
        input_tokens=1000,
        max_output_tokens=500,
    )


async def run_concurrently(
    engine,
    worker_count,
    operation,
):

    barrier = asyncio.Barrier(worker_count)

    async def worker():

        async with engine.connect() as connection:

            async with AsyncSession(
                bind=connection,
                expire_on_commit=False,
            ) as session:

                await barrier.wait()

                return await operation(session)

    async with asyncio.timeout(45):

        async with asyncio.TaskGroup() as group:

            tasks = [
                group.create_task(worker())
                for _ in range(worker_count)
            ]

    return [
        task.result()
        for task in tasks
    ]

async def test_concurrent_inr_reservations(
    concurrency_engine,
):

    team_id, api_key_id = await create_test_team(
        concurrency_engine,
        budget_inr="0.100",
        token_budget=1000000,
    )

    async def operation(session):

        try:
            return await create_reservation(
                session,
                team_id,
                api_key_id,
            )

        except InsufficientINRBudgetError:
            return "inr_rejected"

    results = await run_concurrently(
        concurrency_engine,
        20,
        operation,
    )

    accepted = [
        result
        for result in results
        if isinstance(result, UUID)
    ]

    rejected = results.count("inr_rejected")

    usage = await get_usage(
        concurrency_engine,
        team_id,
    )

    count = await get_reservation_count(
        concurrency_engine,
        team_id,
    )

    print("\n--- INR Concurrency Test ---")

    print("Total requests:", len(results))
    print("Accepted:", len(accepted))
    print("Rejected:", rejected)
    print("Reserved INR:", usage.reserved_inr)
    print("Reserved tokens:", usage.reserved_tokens)
    print("Reservation records:", count)

    assert len(results) == 20

    assert len(accepted) == 4
    assert rejected == 16

    assert len(set(accepted)) == 4

    assert usage.reserved_inr == Decimal("0.100")
    assert usage.reserved_tokens == 6000

    assert usage.spent_inr == Decimal("0")
    assert usage.used_tokens == 0

    assert count == 4

async def test_concurrent_token_reservations(
    concurrency_engine,
):

    team_id, api_key_id = await create_test_team(
        concurrency_engine,
        budget_inr="500",
        token_budget=6000,
    )

    async def operation(session):

        try:
            return await create_reservation(
                session,
                team_id,
                api_key_id,
            )

        except InsufficientTokenBudgetError:
            return "token_rejected"

    results = await run_concurrently(
        concurrency_engine,
        20,
        operation,
    )

    accepted = [
        result
        for result in results
        if isinstance(result, UUID)
    ]

    rejected = results.count("token_rejected")

    usage = await get_usage(
        concurrency_engine,
        team_id,
    )

    count = await get_reservation_count(
        concurrency_engine,
        team_id,
    )

    print("\n--- Token Concurrency Test ---")

    print("Total requests:", len(results))
    print("Accepted:", len(accepted))
    print("Rejected:", rejected)
    print("Reserved INR:", usage.reserved_inr)
    print("Reserved tokens:", usage.reserved_tokens)
    print("Reservation records:", count)

    assert len(results) == 20

    assert len(accepted) == 4
    assert rejected == 16

    assert len(set(accepted)) == 4

    assert usage.reserved_tokens == 6000
    assert usage.reserved_inr == Decimal("0.100")

    assert usage.spent_inr == Decimal("0")
    assert usage.used_tokens == 0

    assert count == 4    

async def test_concurrent_idempotent_settlement(
    concurrency_engine,
):

    team_id, api_key_id = await create_test_team(
        concurrency_engine,
        budget_inr="500",
        token_budget=1000000,
    )

    async with AsyncSession(
        concurrency_engine,
        expire_on_commit=False,
    ) as session:

        reservation_id = await create_reservation(
            session,
            team_id,
            api_key_id,
        )

    async def operation(session):

        return await budget_service.settle(
            session,
            team_id=team_id,
            reservation_id=reservation_id,
            prompt_tokens=1000,
            completion_tokens=100,
            total_tokens=1100,
        )

    results = await run_concurrently(
        concurrency_engine,
        10,
        operation,
    )

    usage = await get_usage(
        concurrency_engine,
        team_id,
    )

    status = await get_reservation_status(
        concurrency_engine,
        reservation_id,
    )

    print("\n--- Settlement Concurrency Test ---")

    print("Settlement requests:", len(results))
    print("Actual spending:", usage.spent_inr)
    print("Used tokens:", usage.used_tokens)
    print("Reserved INR:", usage.reserved_inr)
    print("Reservation status:", status)

    assert len(results) == 10

    assert all(
        result.actual_cost_inr == Decimal("0.013")
        for result in results
    )

    assert usage.spent_inr == Decimal("0.013")
    assert usage.used_tokens == 1100

    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0

    assert status == "settled"        

async def test_concurrent_idempotent_release(
    concurrency_engine,
):

    team_id, api_key_id = await create_test_team(
        concurrency_engine,
        budget_inr="500",
        token_budget=1000000,
    )

    async with AsyncSession(
        concurrency_engine,
        expire_on_commit=False,
    ) as session:

        reservation_id = await create_reservation(
            session,
            team_id,
            api_key_id,
        )

    async def operation(session):

        await budget_service.release(
            session,
            team_id=team_id,
            reservation_id=reservation_id,
        )

        return True

    results = await run_concurrently(
        concurrency_engine,
        10,
        operation,
    )

    usage = await get_usage(
        concurrency_engine,
        team_id,
    )

    status = await get_reservation_status(
        concurrency_engine,
        reservation_id,
    )

    print("\n--- Release Concurrency Test ---")

    print("Release requests:", len(results))
    print("Spent INR:", usage.spent_inr)
    print("Reserved INR:", usage.reserved_inr)
    print("Used tokens:", usage.used_tokens)
    print("Reserved tokens:", usage.reserved_tokens)
    print("Reservation status:", status)

    assert len(results) == 10
    assert all(results)

    assert usage.spent_inr == Decimal("0")
    assert usage.used_tokens == 0

    assert usage.reserved_inr == Decimal("0")
    assert usage.reserved_tokens == 0

    assert status == "released"       