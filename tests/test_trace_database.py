from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError

from backend.gateway.tracing.events import RequestTrace
from backend.gateway.tracing.repository import get_trace, insert_batch
from backend.shared.models import APIKey, GatewayTrace, Team
from backend.shared.security import generate_api_key, get_api_key_prefix, hash_api_key

pytestmark = pytest.mark.anyio


async def make_event(db):
    team = await db.scalar(insert(Team).values(
        name=f"trace-{uuid4().hex[:12]}", rpm=60, budget_inr=Decimal("500"),
        routing_policy="cheapest", blocked_topics=[], is_active=True,
    ).returning(Team.id))
    raw = generate_api_key()
    key = await db.scalar(insert(APIKey).values(
        team_id=team, name="Trace test", key_prefix=get_api_key_prefix(raw),
        key_hash=hash_api_key(raw), is_active=True,
    ).returning(APIKey.id))
    return RequestTrace(request_id=uuid4(), team_id=team, api_key_id=key,
                        duration_ms=52, http_status=200, outcome="success",
                        provider="mock-primary", cache="HIT")


async def read(db, event):
    return await get_trace(db, team_id=event.team_id, request_id=event.request_id)


async def test_roundtrip(db_connection):
    db = db_connection
    event = await make_event(db)
    assert await insert_batch(db, (event,)) == 1
    assert await read(db, event) == event


async def test_cancelled_stream(db_connection):
    db = db_connection
    event = (await make_event(db)).model_copy(update=dict(
        outcome="cancelled", streaming=True, attempts=1, cache=None, http_status=None))
    assert await insert_batch(db, (event,)) == 1
    assert await read(db, event) == event


async def test_team_scope(db_connection):
    db = db_connection
    a, b = await make_event(db), await make_event(db)
    b = b.model_copy(update={"request_id": a.request_id})
    await insert_batch(db, (a,))
    assert await read(db, b) is None
    assert await insert_batch(db, (b,)) == 1
    assert await read(db, a) == a
    assert await read(db, b) == b


async def test_cross_team_key_rejected(db_connection):
    db = db_connection
    a, b = await make_event(db), await make_event(db)
    bad = b.model_copy(update={"api_key_id": a.api_key_id})
    with pytest.raises(ValueError):
        await insert_batch(db, (a, bad))
    assert await read(db, a) is None
    assert await read(db, b) is None


async def test_duplicate_preserves_original(db_connection):
    db = db_connection
    a = await make_event(db)
    replay = a.model_copy(update={"duration_ms": 999})
    assert await insert_batch(db, (a, replay)) == 1
    assert await insert_batch(db, (replay,)) == 0
    assert await read(db, a) == a


async def test_mixed_batch(db_connection):
    db = db_connection
    a, b = await make_event(db), await make_event(db)
    assert await insert_batch(db, (a, b)) == 2
    assert await read(db, b) == b


async def test_batch_limits():
    assert await insert_batch(None, ()) == 0
    with pytest.raises(TypeError):
        await insert_batch(None, (object(),))
    with pytest.raises(ValueError):
        await insert_batch(None, (None,) * 513)


@pytest.mark.parametrize("changes", [
    dict(duration_ms=-1), dict(attempts=-1), dict(outcome="unknown"),
    dict(http_status=99), dict(provider="unknown"), dict(cache="INVALID"),
])
async def test_constraints(db_connection, changes):
    db = db_connection
    event = await make_event(db)
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(insert(GatewayTrace.__table__).values(event.model_dump() | changes))


async def test_app_permissions(db_connection):
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        granted = await db_connection.scalar(text(
            "SELECT has_table_privilege('tomato_app', 'public.gateway_traces', :priv)"
        ), {"priv": privilege})
        assert granted == (privilege in ("SELECT", "INSERT"))
