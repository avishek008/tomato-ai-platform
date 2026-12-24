"""Opt-in, reviewed public FAQ reuse. No inference or billing on cache hits."""
import asyncio
import logging
import time
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import text

from backend.gateway.cache.eligibility import candidate, cacheable_answer, _digest
from backend.gateway.cache.repository import CacheScope, nearest, store
from backend.gateway.schemas import ChatCompletionResponse

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lookup:
    scope: CacheScope
    prompt_hash: str
    vector: list[float]
    approved: str


async def setup_cache(state, settings):
    state.cache_encoder = None
    if not settings.cache_enabled or not settings.cache_approved_answers:
        return
    try:
        from backend.gateway.cache.embeddings import MiniLM
        state.cache_encoder = await asyncio.to_thread(MiniLM)
    except Exception as exc:
        log.warning("Cache startup skipped (%s)", type(exc).__name__)


async def lookup(state, settings, session, executor, tenant, request, redacted,
                 failed_provider, headers):
    headers["X-Tomato-Cache"] = "BYPASS"
    try:
        encoder = getattr(state, "cache_encoder", None)
        if encoder is None or not settings.cache_enabled:
            return None, None
        item = candidate(
            request, team_id=tenant.team_id, enabled=settings.cache_enabled,
            policy_version=_digest("v1", sorted(tenant.blocked_topics)),
            routing_policy=tenant.routing_policy, redacted=redacted,
            failed_provider=failed_provider,
        )
        if item is None:
            return None, None
        approved = settings.cache_approved_answers.get(" ".join(item.text.lower().split()))
        if not approved or not approved.strip() or len(approved.encode()) > 8192:
            return None, None
        first = executor.engine.rank_providers(
            policy=tenant.routing_policy, requested_model=request.model,
            input_tokens=request.routing_input_tokens(), output_tokens=request.max_tokens,
        )[0]
        model = executor.metadata[first].model
        if model == "openrouter/free":
            return None, None
        scope = CacheScope(item.team_id, _digest(item.scope_hash, approved),
                           first, model, encoder.model_id)
        async with asyncio.timeout(0.5):
            vector = await encoder.embed(item.text)
        if vector is None:
            return None, None
        plan = Lookup(scope, item.prompt_hash, vector, approved)
        async with session.begin():
            await session.execute(text("SET LOCAL statement_timeout = '300ms'"))
            hit = await nearest(session, scope, embedding=vector,
                                threshold=settings.cache_similarity_threshold)
        if hit is None or hit["answer"] != approved:
            headers["X-Tomato-Cache"] = "MISS"
            return plan, None
        completion = ChatCompletionResponse(
            id="chatcmpl-" + uuid4().hex, created=int(time.time()), model=model,
            choices=[dict(index=0, message=dict(role="assistant", content=approved),
                          finish_reason="stop")],
            usage=dict(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        )
        headers.update({
            "X-Tomato-Cache": "HIT",
            "X-Tomato-Provider": first,
            "X-Tomato-Fallback": "false",
            "X-Tomato-Estimated-Saved-Tokens": str(hit["source_tokens"]),
            "X-Tomato-Estimated-Saved-INR": format(hit["source_cost_inr"], "f"),
        })
        return None, completion
    except Exception as exc:
        log.warning("Cache lookup skipped (%s)", type(exc).__name__)
        return None, None


async def remember(plan, session, settings, budget, completion, provider, fallback):
    if plan is None or fallback or provider != plan.scope.provider:
        return
    try:
        if completion.model != plan.scope.model or len(completion.choices) != 1:
            return
        answer = completion.choices[0].message.content
        if not cacheable_answer(completion, approved=answer == plan.approved):
            return
        async with session.begin():
            await session.execute(text("SET LOCAL statement_timeout = '300ms'"))
            result = await session.execute(text("""
                SELECT total_tokens, actual_inr FROM budget_reservations
                WHERE request_id=:request AND team_id=:team AND provider=:provider
                  AND attempt_number=:attempt AND status='settled'
            """), dict(request=budget.request_id, team=plan.scope.team_id,
                       provider=provider, attempt=budget.attempt_number))
            row = result.mappings().one_or_none()
            if row is None or row["total_tokens"] != completion.usage.total_tokens:
                return
            await store(session, plan.scope, prompt_hash=plan.prompt_hash,
                        embedding=plan.vector, answer=answer,
                        source_tokens=row["total_tokens"], source_cost_inr=row["actual_inr"],
                        ttl_seconds=settings.cache_ttl_seconds)
    except Exception as exc:
        log.warning("Cache write skipped (%s)", type(exc).__name__)
