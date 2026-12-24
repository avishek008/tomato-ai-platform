import importlib
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from backend.gateway.cache import service
from backend.shared.config import get_settings

pytestmark = pytest.mark.anyio
router = importlib.import_module("backend.gateway.router")
URL = "/v1/chat/completions"
QUESTION = "What is the refund policy?"
ANSWER = "Mock response: " + QUESTION


def payload(question=QUESTION, **options):
    return dict(model="auto", temperature=0, messages=[
        dict(role="user", content=question)
    ]) | options


@pytest.fixture
def cache(monkeypatch):
    settings = get_settings().model_copy(update={
        "cache_enabled": True, "cache_similarity_threshold": 0.95,
        "cache_ttl_seconds": 3600,
        "cache_approved_answers": {QUESTION.lower(): ANSWER},
    })
    encoder = SimpleNamespace(model_id="unit-test", embed=AsyncMock(return_value=[1., 0., 0.]))
    monkeypatch.setattr(router, "get_settings", lambda: settings)

    async def inject(state, *args):
        return await service.lookup(SimpleNamespace(cache_encoder=encoder), *args)

    monkeypatch.setattr(router, "lookup", inject)
    return settings, encoder


async def send(client, expected, **kwargs):
    r = await client.post(URL, json=payload(**kwargs))
    assert r.status_code == 200
    assert r.headers["X-Tomato-Cache"] == expected
    return r


async def test_hit_without_billing(authenticated_client, db_connection, cache):
    first = await send(authenticated_client, "MISS")
    second = await send(authenticated_client, "HIT")
    assert first.json()["id"] != second.json()["id"]
    assert second.json()["choices"][0]["message"]["content"] == ANSWER
    assert second.json()["usage"] == dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    assert second.headers["X-Tomato-Provider"] == first.headers["X-Tomato-Provider"]
    assert second.headers["X-Tomato-Fallback"] == "false"
    ids = [r.headers["X-Tomato-Request-ID"] for r in (first, second)]
    assert ids[0] != ids[1]
    from uuid import UUID
    rows = (await db_connection.execute(text("""
        SELECT request_id, total_tokens, actual_inr, status FROM budget_reservations
        WHERE request_id IN (:first, :second)
    """), dict(first=UUID(ids[0]), second=UUID(ids[1])))).mappings().all()
    assert len(rows) == 1 and rows[0]["request_id"] == UUID(ids[0])
    assert rows[0]["status"] == "settled"
    assert int(second.headers["X-Tomato-Estimated-Saved-Tokens"]) == rows[0]["total_tokens"]
    assert Decimal(second.headers["X-Tomato-Estimated-Saved-INR"]) == rows[0]["actual_inr"]


async def test_approved_paraphrase(authenticated_client, cache):
    cache[0].cache_approved_answers["what is your refund policy?"] = ANSWER
    await send(authenticated_client, "MISS")
    await send(authenticated_client, "HIT", question="What is your refund policy?")


async def test_isolated_teams(authenticated_client, cache):
    client = authenticated_client
    await send(client, "MISS")
    team = await client.post("/api/eval/team", json={"rpm": 60, "budget_inr": 500})
    client.headers["Authorization"] = "Bearer " + team.json()["api_key"]
    await send(client, "MISS")


async def test_unapproved_answer(authenticated_client, cache):
    cache[0].cache_approved_answers[QUESTION.lower()] = "Different answer"
    await send(authenticated_client, "MISS")
    await send(authenticated_client, "MISS")


async def test_disabled(authenticated_client, cache):
    cache[0].cache_enabled = False
    await send(authenticated_client, "BYPASS")
    cache[1].embed.assert_not_called()


async def test_busy(authenticated_client, cache):
    cache[1].embed.return_value = None
    await send(authenticated_client, "BYPASS")


async def test_bypass(authenticated_client, cache):
    await send(authenticated_client, "BYPASS", temperature=0.7)
    await send(authenticated_client, "BYPASS", question="Refund ORD-1001")
    cache[1].embed.assert_not_called()


async def test_lookup_error(authenticated_client, cache, monkeypatch):
    monkeypatch.setattr(service, "nearest", AsyncMock(side_effect=RuntimeError()))
    await send(authenticated_client, "BYPASS")


async def test_store_error(authenticated_client, cache, monkeypatch):
    write = AsyncMock(side_effect=RuntimeError())
    monkeypatch.setattr(service, "store", write)
    result = await send(authenticated_client, "MISS")
    write.assert_awaited_once()
    assert result.json()["usage"]["total_tokens"] > 0
