from decimal import Decimal

import pytest

from sqlalchemy import func, select

from backend.shared.models import Team, APIKey

from backend.shared.security import hash_api_key


EVAL_TEAM_ENDPOINT = "/api/eval/team"


@pytest.mark.anyio
async def test_create_team_success(eval_client):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={
            "rpm": 60,
            "budget_inr": 500,
            "blocked_topics": ["gambling", "politics"],
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert set(data.keys()) == {"api_key"}
    assert data["api_key"].startswith("tm_")

    assert response.headers["cache-control"] == "no-store"


@pytest.mark.anyio
async def test_create_team_without_body(eval_client):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT
    )

    assert response.status_code == 200
    assert "api_key" in response.json()


@pytest.mark.anyio
async def test_create_team_empty_json(eval_client):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={},
    )

    assert response.status_code == 200
    assert "api_key" in response.json()


@pytest.mark.anyio
async def test_team_saved_in_database(
    eval_client,
    db_connection,
):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={
            "rpm": 75,
            "budget_inr": 250,
            "blocked_topics": ["gambling"],
        },
    )

    assert response.status_code == 200

    raw_key = response.json()["api_key"]

    key_digest = hash_api_key(raw_key)

    query = (
        select(
            Team.id,
            Team.name,
            Team.rpm,
            Team.budget_inr,
            Team.blocked_topics,
            Team.routing_policy,
            Team.is_active,
        )
        .join(APIKey, Team.id == APIKey.team_id)
        .where(APIKey.key_hash == key_digest)
    )

    result = await db_connection.execute(query)

    team = result.mappings().one()

    assert team["rpm"] == 75
    assert team["budget_inr"] == Decimal("250")
    assert team["blocked_topics"] == ["gambling"]
    assert team["routing_policy"] == "cheapest"
    assert team["is_active"] is True


@pytest.mark.anyio
async def test_api_key_stored_as_hash(
    eval_client,
    db_connection,
):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={},
    )

    assert response.status_code == 200

    raw_key = response.json()["api_key"]

    expected_hash = hash_api_key(raw_key)

    query = select(
        APIKey.key_hash,
        APIKey.key_prefix,
        APIKey.is_active,
    ).where(
        APIKey.key_hash == expected_hash
    )

    result = await db_connection.execute(query)

    stored_key = result.mappings().one()

    assert stored_key["key_hash"] == expected_hash
    assert stored_key["key_hash"] != raw_key
    assert stored_key["key_prefix"] == raw_key[:12]
    assert stored_key["is_active"] is True


@pytest.mark.anyio
async def test_multiple_teams_unique_keys(eval_client):

    first_response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={},
    )

    second_response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    first_key = first_response.json()["api_key"]
    second_key = second_response.json()["api_key"]

    assert first_key != second_key


@pytest.mark.anyio
async def test_negative_budget_rejected(
    eval_client,
    db_connection,
):

    before = await db_connection.scalar(
        select(func.count()).select_from(Team)
    )

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={"budget_inr": -100},
    )

    assert response.status_code == 422

    after = await db_connection.scalar(
        select(func.count()).select_from(Team)
    )

    assert before == after


@pytest.mark.anyio
async def test_negative_rpm_rejected(eval_client):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={"rpm": -5},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_zero_budget_accepted(eval_client):

    response = await eval_client.post(
        EVAL_TEAM_ENDPOINT,
        json={"budget_inr": 0},
    )

    assert response.status_code == 200
    assert "api_key" in response.json()