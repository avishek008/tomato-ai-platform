from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.gateway.tracing.events import RequestTrace
from backend.gateway.tracing.repository import get_trace
from backend.gateway.tracing.writer import tracing_lifespan
from backend.shared.models import APIKey, Team
from backend.shared.security import generate_api_key, get_api_key_prefix, hash_api_key

pytestmark = pytest.mark.anyio


async def test_writer_postgres(db_connection):
    db = db_connection
    team = await db.scalar(insert(Team).values(
        name=f"writer-{uuid4().hex[:12]}", rpm=60, budget_inr=500,
        routing_policy="cheapest", blocked_topics=[], is_active=True,
    ).returning(Team.id))
    raw = generate_api_key()
    key = await db.scalar(insert(APIKey).values(
        team_id=team, name="Writer test", key_prefix=get_api_key_prefix(raw),
        key_hash=hash_api_key(raw), is_active=True,
    ).returning(APIKey.id))
    item = RequestTrace(team_id=team, api_key_id=key, request_id=uuid4(),
                        duration_ms=14, outcome="success", http_status=200)
    sessions = async_sessionmaker(bind=db, join_transaction_mode="create_savepoint")
    state = SimpleNamespace()
    async with tracing_lifespan(state, sessions):
        assert state.trace_pipeline.offer(item)
        assert state.trace_pipeline.offer(item)
    assert state.trace_writer_stats.inserted == 1
    assert state.trace_writer_stats.duplicates == 1
    assert state.trace_pipeline.stats.failed == 0
    assert await get_trace(db, team_id=team, request_id=item.request_id) == item
    assert not state.trace_pipeline.offer(item)


async def test_writer_rollback(db_connection):
    sessions = async_sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint")
    state = SimpleNamespace()
    item = RequestTrace(team_id=uuid4(), api_key_id=uuid4(), request_id=uuid4(),
                        duration_ms=10, outcome="error")
    async with tracing_lifespan(state, sessions):
        assert state.trace_pipeline.offer(item)
    assert state.trace_pipeline.stats.failed == 1
    assert state.trace_writer_stats.committed_batches == 0
    assert await get_trace(db_connection, team_id=item.team_id, request_id=item.request_id) is None
