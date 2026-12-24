from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError

from backend.gateway.cache.repository import CacheScope, nearest, store
from backend.shared.models import Team

pytestmark = pytest.mark.anyio


async def scope_for(db):
    team = await db.scalar(insert(Team).values(
        name=f"cache-{uuid4().hex[:12]}", rpm=60, budget_inr=Decimal("500"),
        routing_policy="cheapest", blocked_topics=[], is_active=True,
    ).returning(Team.id))
    return CacheScope(team, "a"*64, "openrouter", "test-model", "test-v1")


async def save(db, scope, **changes):
    kwargs = dict(prompt_hash="b"*64, embedding=[1, 0, 0], answer="first",
                  source_tokens=12, source_cost_inr=Decimal("0"), ttl_seconds=60)
    return await store(db, scope, **(kwargs | changes))


async def find(db, scope, vector=(1, 0, 0), threshold=0.95):
    return await nearest(db, scope, embedding=list(vector), threshold=threshold)


async def test_similarity(db_connection):
    db = db_connection
    scope = await scope_for(db)
    assert await find(db, scope) is None
    key = await save(db, scope)
    hit = await find(db, scope, threshold=1)
    assert hit["id"] == key and hit["similarity"] == pytest.approx(1)
    assert hit["source_cost_inr"] == 0 and hit["source_tokens"] == 12
    near = [0.99, 0.1, 0]
    assert (await find(db, scope, near))["similarity"] == pytest.approx(0.994937, abs=1e-5)
    assert await find(db, scope, near, 0.999) is None
    assert await find(db, scope, [0, 1, 0]) is None
    await save(db, scope, prompt_hash="c"*64, answer="closer", embedding=near)
    assert (await find(db, scope, near))["answer"] == "closer"


async def test_team_isolation(db_connection):
    db = db_connection
    a, b = await scope_for(db), await scope_for(db)
    await save(db, a)
    assert await find(db, b) is None
    await save(db, b, answer="second")
    assert (await find(db, a))["answer"] == "first"
    assert (await find(db, b))["answer"] == "second"


@pytest.mark.parametrize("field", ["scope_hash", "provider", "model", "embedding_model"])
async def test_scope(db_connection, field):
    scope = await scope_for(db_connection)
    await save(db_connection, scope)
    assert await find(db_connection, replace(scope, **{field: "d"*64})) is None


async def test_dimensions(db_connection):
    db = db_connection
    scope = await scope_for(db)
    await save(db, scope)
    assert await find(db, scope, [1, 0]) is None
    await save(db, scope, embedding=[1, 0], answer="two", prompt_hash="e"*64)
    assert (await find(db, scope))["answer"] == "first"
    assert (await find(db, scope, [1, 0]))["answer"] == "two"


async def test_expiry_and_refresh(db_connection):
    db = db_connection
    scope = await scope_for(db)
    key = await save(db, scope)
    await db.execute(text("""
        UPDATE semantic_cache_entries
        SET created_at=statement_timestamp()-interval '2 minutes',
            expires_at=statement_timestamp()-interval '1 minute'
        WHERE id=:key
    """), {"key": key})
    assert await find(db, scope) is None
    assert await save(db, scope, answer="new", source_cost_inr=Decimal("0.25")) == key
    hit = await find(db, scope)
    assert hit["answer"] == "new" and hit["source_cost_inr"] == Decimal("0.25")


@pytest.mark.parametrize("bad", [
    {"source_cost_inr": Decimal("-1")}, {"source_tokens": 0},
    {"prompt_hash": "invalid"}, {"answer": " "},
])
async def test_db_checks(db_connection, bad):
    scope = await scope_for(db_connection)
    with pytest.raises(IntegrityError):
        async with db_connection.begin_nested():
            await save(db_connection, scope, **bad)


@pytest.mark.parametrize("bad", [[], [0, 0], [True], [float("inf")], [float("nan")]])
async def test_bad_vector(bad):
    with pytest.raises(ValueError):
        await find(None, None, bad)


@pytest.mark.parametrize("threshold", [-1, 1.1, True, float("nan")])
async def test_bad_threshold(threshold):
    with pytest.raises(ValueError):
        await find(None, None, threshold=threshold)


@pytest.mark.parametrize("ttl", [0, -1, True, 31536001])
async def test_bad_ttl(ttl):
    with pytest.raises(ValueError):
        await save(None, None, ttl_seconds=ttl)
