"""Opt-in, offline MiniLM, PostgreSQL and Redis test with the real ASGI lifespan."""
import os
from decimal import Decimal
from time import perf_counter
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.control_plane.router import router as eval_router
from backend.gateway import main as gateway
from backend.gateway.router import router as chat_router
from backend.shared.config import get_settings
from backend.shared.database import get_db

ASK = "How can I get a refund for my order?"
REPHRASE = "How do I request a refund on my purchase?"
CANCEL = "How can I cancel a refund for my order?"
ANSWER = "Mock response: " + ASK


@pytest.mark.anyio
@pytest.mark.skipif(os.getenv("RUN_CACHE_E2E") != "1", reason="Requires local MiniLM files")
async def test_real_cache_roundtrip(db_connection, test_redis, monkeypatch):
    settings = get_settings()
    assert settings.provider_mode == "mock", "Use PROVIDER_MODE=mock"
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(gateway, "settings", settings)
    monkeypatch.setattr(settings, "cache_enabled", True)
    monkeypatch.setattr(settings, "cache_similarity_threshold", 0.95)
    monkeypatch.setattr(settings, "cache_ttl_seconds", 3600)
    # Identical approval for CANCEL is deliberate in this isolated negative test.
    # Only the intent scope can prevent cross-intent reuse at the lower threshold.
    monkeypatch.setattr(settings, "cache_approved_answers", {
        question.lower(): ANSWER for question in (ASK, REPHRASE, CANCEL)
    })
    app = FastAPI(lifespan=gateway.lifespan)
    app.include_router(eval_router)
    app.include_router(chat_router)

    async def test_session():
        async with AsyncSession(bind=db_connection, join_transaction_mode="create_savepoint",
                                expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = test_session
    async with app.router.lifespan_context(app):
        encoder = app.state.cache_encoder
        assert encoder is not None, "Check cached ONNX model, tokenizer and dependencies"
        vectors = [await encoder.embed(q) for q in (ASK, REPHRASE, CANCEL)]
        assert all(v is not None and len(v) == 384 for v in vectors)
        same, other = [sum(a*b for a, b in zip(vectors[0], v)) for v in vectors[1:]]
        print(f"MiniLM paraphrase={same:.6f} cancellation={other:.6f}")
        assert 0.80 < same < 0.95 and other > 0.80
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as client:
            team = await client.post("/api/eval/team", json={"rpm": 60, "budget_inr": 500})
            assert team.status_code == 200
            client.headers["Authorization"] = "Bearer " + team.json()["api_key"]
            ids = set()

            async def check(question, expected):
                start = perf_counter()
                r = await client.post("/v1/chat/completions", json={
                    "model": "auto", "temperature": 0,
                    "messages": [{"role": "user", "content": question}],
                })
                elapsed = (perf_counter() - start) * 1000
                assert r.status_code == 200
                status = r.headers.get("X-Tomato-Cache")
                print(f"threshold={settings.cache_similarity_threshold} {status} {elapsed:.1f} ms")
                assert status == expected
                rid = UUID(r.headers["X-Tomato-Request-ID"])
                assert rid not in ids
                ids.add(rid)
                rows = (await db_connection.execute(text("""
                    SELECT team_id, status, actual_inr, total_tokens FROM budget_reservations
                    WHERE request_id = :rid
                """), {"rid": rid})).mappings().all()
                data = r.json()
                answer = data["choices"][0]["message"]["content"]
                if expected == "HIT":
                    assert not rows
                    assert answer == ANSWER
                    assert data["usage"] == dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)
                    assert int(r.headers["X-Tomato-Estimated-Saved-Tokens"]) == source["total_tokens"]
                    assert Decimal(r.headers["X-Tomato-Estimated-Saved-INR"]) == source["actual_inr"]
                else:
                    assert answer == "Mock response: " + question
                    assert len(rows) == 1 and rows[0]["status"] == "settled"
                    assert rows[0]["total_tokens"] == data["usage"]["total_tokens"] > 0
                    return rows[0]

            source = await check(ASK, "MISS")
            dims = (await db_connection.execute(text("""
                SELECT vector_dims(embedding) FROM semantic_cache_entries
                WHERE team_id=:team AND embedding_model=:model AND answer=:answer
            """), {"team": source["team_id"], "model": encoder.model_id,
                   "answer": ANSWER})).scalars().all()
            assert dims == [384]
            await check(ASK, "HIT")
            await check(REPHRASE, "MISS")
            # Test only. No environment file or production setting changes.
            monkeypatch.setattr(settings, "cache_similarity_threshold", 0.80)
            await check(REPHRASE, "HIT")
            await check(CANCEL, "MISS")
            await check("Refund order ORD-1001", "BYPASS")
            print("Verified 384-D storage, two unbilled hits and cancellation isolation")
