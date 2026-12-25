"""Test the mock gateway, PostgreSQL writer, ledger and trace read API together."""
from time import perf_counter
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.control_plane.router import router as eval_router
from backend.gateway.router import router as chat_router
from backend.gateway.tracing.api import router as trace_router
from backend.gateway.tracing.middleware import TraceMiddleware
from backend.gateway.tracing.writer import tracing_lifespan
from backend.shared.database import get_db

pytestmark = pytest.mark.anyio


@pytest.fixture
async def trace_stack(db_connection, test_redis):
    app = FastAPI()
    app.state.redis = test_redis
    app.add_middleware(TraceMiddleware)
    for router in (eval_router, chat_router, trace_router):
        app.include_router(router)
    sessions = async_sessionmaker(bind=db_connection, class_=AsyncSession,
                                  join_transaction_mode="create_savepoint", expire_on_commit=False)

    async def session():
        async with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        team = await client.post("/api/eval/team", json={"rpm": 60, "budget_inr": 500})
        assert team.status_code == 200
        client.headers["Authorization"] = "Bearer " + team.json()["api_key"]
        yield app, client, sessions


@pytest.mark.parametrize("failure", [False, True], ids=["stored", "writer-error"])
async def test_chat_to_analytics(trace_stack, db_connection, failure):
    app, client, sessions = trace_stack

    async def fail_insert(db, events):
        # A real PostgreSQL statement failure in the writer's own test savepoint.
        await db.execute(text("SELECT 1 / 0"))

    async with tracing_lifespan(app.state, sessions, insert=fail_insert if failure else None):
        started = perf_counter()
        response = await client.post("/v1/chat/completions", json={
            "model": "auto", "messages": [{"role": "user", "content": "Trace demo"}],
        })
        elapsed = (perf_counter() - started) * 1000
        assert response.status_code == 200
        rid = UUID(response.headers["X-Tomato-Request-ID"])
    # Drain before reusing the single rollback fixture connection.
    stats = app.state.trace_pipeline.stats
    assert stats.accepted == 1 and stats.abandoned == 0
    assert stats.failed == int(failure)
    assert app.state.trace_writer_stats.inserted == int(not failure)
    ledger = (await db_connection.execute(text("""
        SELECT status, total_tokens FROM budget_reservations WHERE request_id=:rid
    """), {"rid": rid})).mappings().one()
    assert ledger["status"] == "settled"
    assert ledger["total_tokens"] == response.json()["usage"]["total_tokens"] > 0
    detail = await client.get(f"/v1/traces/{rid}")
    summary = await client.get("/v1/traces/summary")
    assert summary.status_code == 200
    assert summary.json()["total"] == int(not failure)
    if failure:
        assert detail.status_code == 404
    else:
        assert detail.status_code == 200
        assert detail.json()["request_id"] == str(rid)
        assert detail.json()["outcome"] == "success"
        assert detail.json()["provider"] == response.headers["X-Tomato-Provider"]
        assert summary.json()["successes"] == 1
        assert summary.json()["p95_ms"] == detail.json()["duration_ms"]
    assert stats.accepted == 1 and stats.dropped_inactive == 0
    print(f"Mock chat {elapsed:.1f} ms, ledger settled, detail HTTP {detail.status_code}")
