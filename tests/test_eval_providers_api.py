import pytest

from backend.gateway.providers.registry import provider_registry


pytestmark = pytest.mark.anyio


PROVIDERS_ENDPOINT = "/api/eval/providers"


async def test_provider_discovery_success(eval_client):

    response = await eval_client.get(
        PROVIDERS_ENDPOINT
    )

    assert response.status_code == 200


async def test_provider_response_structure(eval_client):

    response = await eval_client.get(
        PROVIDERS_ENDPOINT
    )

    data = response.json()

    assert set(data.keys()) == {"providers"}

    assert isinstance(data["providers"], list)


async def test_registered_providers_returned(eval_client):

    response = await eval_client.get(
        PROVIDERS_ENDPOINT
    )

    providers = response.json()["providers"]

    assert providers == provider_registry.list_providers()

    assert len(providers) >= 2


async def test_provider_names_unique(eval_client):

    response = await eval_client.get(
        PROVIDERS_ENDPOINT
    )

    providers = response.json()["providers"]

    assert len(providers) == len(set(providers))


async def test_provider_post_rejected(eval_client):

    response = await eval_client.post(
        PROVIDERS_ENDPOINT
    )

    assert response.status_code == 405