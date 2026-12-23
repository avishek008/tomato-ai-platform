import pytest

from sqlalchemy import select, update

from backend.shared.models import APIKey, Team
from backend.shared.security import hash_api_key


pytestmark = pytest.mark.anyio


CHAT_ENDPOINT = "/v1/chat/completions"


def create_payload():
    return {
        "model": "auto",
        "messages": [
            {
                "role": "user",
                "content": "Hello",
            }
        ],
    }


async def test_missing_api_key(eval_client):

    response = await eval_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_invalid_api_key(eval_client):

    response = await eval_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
        headers={
            "Authorization": "Bearer tm_invalid_example"
        },
    )

    assert response.status_code == 401


async def test_wrong_authorization_scheme(eval_client):

    response = await eval_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
        headers={
            "Authorization": "Basic example"
        },
    )

    assert response.status_code == 401


async def test_valid_api_key(authenticated_client):

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 200


async def test_revoked_api_key(
    authenticated_client,
    db_connection,
):

    api_key = authenticated_client.headers[
        "Authorization"
    ].removeprefix("Bearer ")

    digest = hash_api_key(api_key)

    await db_connection.execute(
        update(APIKey)
        .where(APIKey.key_hash == digest)
        .values(is_active=False)
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 401


async def test_disabled_team(
    authenticated_client,
    db_connection,
):

    api_key = authenticated_client.headers[
        "Authorization"
    ].removeprefix("Bearer ")

    digest = hash_api_key(api_key)

    team_id = await db_connection.scalar(
        select(APIKey.team_id)
        .where(APIKey.key_hash == digest)
    )

    await db_connection.execute(
        update(Team)
        .where(Team.id == team_id)
        .values(is_active=False)
    )

    response = await authenticated_client.post(
        CHAT_ENDPOINT,
        json=create_payload(),
    )

    assert response.status_code == 403