from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.router import router as eval_router
from backend.gateway.router import router as chat_router
from backend.gateway.streaming.executor import StreamingExecutor, StreamingExecutionError
from backend.gateway.streaming.schemas import ChatCompletionChunk
from backend.gateway.tracing.middleware import TraceMiddleware
from backend.shared.database import get_db

pytestmark = pytest.mark.anyio


class Recorder:
    def __init__(self):
        self.events = []

    def offer(self, event):
        self.events.append(event)
        return True


@pytest.fixture
async def traced(db_connection, test_redis):
    app = FastAPI()
    app.state.redis = test_redis
    app.state.trace_pipeline = Recorder()
    app.add_middleware(TraceMiddleware)
    app.include_router(eval_router)
    app.include_router(chat_router)

    async def session():
        async with AsyncSession(bind=db_connection, join_transaction_mode="create_savepoint",
                                expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        team = await client.post("/api/eval/team", json={"rpm": 60, "budget_inr": 500,
                                                        "blocked_topics": ["forbidden"]})
        assert team.status_code == 200
        client.headers["Authorization"] = "Bearer " + team.json()["api_key"]
        yield client, app.state.trace_pipeline.events, app


async def chat(traced, stream=False, question="Hello"):
    client, events, _ = traced
    result = await client.post("/v1/chat/completions", json={
        "model": "auto", "messages": [{"role": "user", "content": question}], "stream": stream,
    })
    assert len(events) == 1
    event = events[0]
    assert UUID(result.headers["X-Tomato-Request-ID"]) == event.request_id
    assert result.status_code == event.http_status
    return result, event


@pytest.mark.parametrize("stream", [False, True])
async def test_success(traced, stream):
    result, event = await chat(traced, stream)
    assert result.status_code == 200
    assert event.outcome == "success" and event.streaming is stream
    assert event.attempts == 1 and event.provider == result.headers["X-Tomato-Provider"]
    if stream:
        assert "[DONE]" in result.text


async def test_reject(traced):
    result, event = await chat(traced, question="forbidden")
    assert result.status_code == 403
    assert event.outcome == "rejected" and event.attempts == 0


async def test_stream_interrupt(traced, monkeypatch):
    async def interrupted(self, **kwargs):
        yield ChatCompletionChunk(id="test", model="mock-model", created=10,
                                  choices=[dict(delta=dict(content="hello"))]), "mock-primary", False
        raise StreamingExecutionError("interrupted")

    monkeypatch.setattr(StreamingExecutor, "execute", interrupted)
    result, event = await chat(traced, stream=True)
    assert result.status_code == 200 and "stream_interrupted" in result.text
    assert event.outcome == "error" and event.streaming


async def test_http_to_postgres(traced, db_connection):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from backend.gateway.tracing.repository import get_trace
    from backend.gateway.tracing.writer import tracing_lifespan

    client, _, app = traced
    sessions = async_sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint")
    async with tracing_lifespan(app.state, sessions):
        result = await client.post("/v1/chat/completions", json={
            "model": "auto", "messages": [{"role": "user", "content": "Hello"}],
        })
        assert result.status_code == 200
    assert app.state.trace_pipeline.stats.accepted == 1
    assert app.state.trace_writer_stats.inserted == 1
    rid = UUID(result.headers["X-Tomato-Request-ID"])
    team = await db_connection.scalar(text(
        "SELECT team_id FROM budget_reservations WHERE request_id=:rid AND status='settled'"
    ), {"rid": rid})
    assert team is not None
    event = await get_trace(db_connection, team_id=team, request_id=rid)
    assert event is not None and event.outcome == "success" and event.attempts == 1
