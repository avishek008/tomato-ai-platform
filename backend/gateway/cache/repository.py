"""Cache storage only. Callers own transactions and must establish eligibility."""
import math
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, Interval, case, func, literal, select
from sqlalchemy.dialects.postgresql import insert

from backend.shared.models.semantic_cache_entry import SemanticCacheEntry as Entry


@dataclass(frozen=True)
class CacheScope:
    team_id: UUID
    scope_hash: str
    provider: str
    model: str
    embedding_model: str


def validate_vector(values):
    if not 1 <= len(values) <= 16000:
        raise ValueError("Invalid dimension")
    if any(type(v) not in (int, float) or not -3.4e38 <= v <= 3.4e38 for v in values):
        raise ValueError("Invalid vector component")
    norm = math.hypot(*values)
    if not norm:
        raise ValueError("Zero embedding")
    return [v / norm for v in values]


async def store(session, scope: CacheScope, *, prompt_hash: str, embedding: list[float],
                answer: str, source_tokens: int, source_cost_inr: Decimal, ttl_seconds: int):
    embedding = validate_vector(embedding)
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 31536000:
        raise ValueError("TTL must be between one second and one year")
    now = func.statement_timestamp(type_=DateTime(timezone=True))
    statement = insert(Entry).values(
        team_id=scope.team_id, scope_hash=scope.scope_hash,
        provider=scope.provider, model=scope.model, embedding_model=scope.embedding_model,
        prompt_hash=prompt_hash, embedding=embedding, answer=answer,
        source_tokens=source_tokens, source_cost_inr=source_cost_inr,
        created_at=now, expires_at=now + literal(timedelta(seconds=ttl_seconds), type_=Interval()),
    )
    update = {key: statement.excluded[key] for key in (
        "embedding", "answer", "source_tokens", "source_cost_inr", "created_at", "expires_at"
    )}
    return await session.scalar(statement.on_conflict_do_update(
        constraint="uq_semantic_cache_key", set_=update
    ).returning(Entry.id))


async def nearest(session, scope: CacheScope, *, embedding: list[float], threshold: float):
    embedding = validate_vector(embedding)
    if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
        raise ValueError("Invalid similarity threshold")
    # SQL AND evaluation order is not guaranteed. Guard the operator with CASE.
    distance = case(
        (func.vector_dims(Entry.embedding) == len(embedding),
         Entry.embedding.cosine_distance(embedding)),
        else_=None,
    )
    query = select(
        Entry.id, Entry.answer, Entry.source_tokens, Entry.source_cost_inr,
        (1.0 - distance).label("similarity"),
    ).where(
        Entry.team_id == scope.team_id, Entry.scope_hash == scope.scope_hash,
        Entry.provider == scope.provider, Entry.model == scope.model,
        Entry.embedding_model == scope.embedding_model,
        Entry.expires_at > func.statement_timestamp(),
        distance <= 1.0 - threshold,
    ).order_by(distance, Entry.created_at.desc(), Entry.id).limit(1)
    return (await session.execute(query)).mappings().first()
