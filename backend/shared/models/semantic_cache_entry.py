"""Persistent candidate answers. Never store a raw prompt or an API key here."""
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Numeric,
    String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.models.base import Base


class SemanticCacheEntry(Base):
    __tablename__ = "semantic_cache_entries"
    __table_args__ = (
        UniqueConstraint("team_id", "scope_hash", "provider", "model", "embedding_model",
                         "prompt_hash", name="uq_semantic_cache_key"),
        Index("ix_semantic_cache_expiry", "expires_at"),
        CheckConstraint("scope_hash ~ '^[0-9a-f]{64}$' AND prompt_hash ~ '^[0-9a-f]{64}$'",
                        name="ck_cache_hashes"),
        CheckConstraint("vector_norm(embedding) > 0", name="ck_cache_nonzero"),
        CheckConstraint("expires_at > created_at", name="ck_cache_ttl"),
        CheckConstraint("source_tokens > 0 AND source_cost_inr >= 0 AND "
                        "source_cost_inr <> 'NaN'::numeric", name="ck_cache_usage"),
        CheckConstraint("length(btrim(provider)) > 0 AND length(btrim(model)) > 0 "
                        "AND length(btrim(embedding_model)) > 0 AND "
                        "length(btrim(answer)) > 0", name="ck_cache_required"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    team_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True),
                                         ForeignKey("teams.id", ondelete="CASCADE"))
    scope_hash: Mapped[str] = mapped_column(String(64))
    prompt_hash: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    embedding_model: Mapped[str] = mapped_column(String(200))
    embedding: Mapped[list[float]] = mapped_column(VECTOR())
    answer: Mapped[str] = mapped_column(Text)
    source_tokens: Mapped[int] = mapped_column(BigInteger)
    source_cost_inr: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
