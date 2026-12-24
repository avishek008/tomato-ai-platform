"""Add team-scoped semantic cache storage. Requires vector in public."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects.postgresql import UUID

revision = "6a7f24c98e31"
down_revision = "4d20133d7acc"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n
                           ON e.extnamespace=n.oid WHERE e.extname='vector' AND n.nspname='public')
            THEN RAISE EXCEPTION 'Enable vector in public before this migration';
            END IF;
        END $$;
    """)
    op.create_table(
        "semantic_cache_entries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("team_id", UUID(as_uuid=True), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("prompt_hash", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("embedding_model", sa.String(200), nullable=False),
        sa.Column("embedding", VECTOR(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("source_tokens", sa.BigInteger(), nullable=False),
        sa.Column("source_cost_inr", sa.Numeric(24, 12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("team_id", "scope_hash", "provider", "model", "embedding_model",
                            "prompt_hash", name="uq_semantic_cache_key"),
        sa.CheckConstraint("scope_hash ~ '^[0-9a-f]{64}$' AND prompt_hash ~ '^[0-9a-f]{64}$'",
                           name="ck_cache_hashes"),
        sa.CheckConstraint("vector_norm(embedding) > 0", name="ck_cache_nonzero"),
        sa.CheckConstraint("expires_at > created_at", name="ck_cache_ttl"),
        sa.CheckConstraint("source_tokens > 0 AND source_cost_inr >= 0 AND "
                           "source_cost_inr <> 'NaN'::numeric", name="ck_cache_usage"),
        sa.CheckConstraint("length(btrim(provider)) > 0 AND length(btrim(model)) > 0 "
                           "AND length(btrim(embedding_model)) > 0 AND "
                           "length(btrim(answer)) > 0", name="ck_cache_required"),
    )
    op.create_index("ix_semantic_cache_expiry", "semantic_cache_entries", ["expires_at"])
    op.execute("REVOKE ALL ON TABLE public.semantic_cache_entries FROM PUBLIC, tomato_app")
    op.execute("GRANT SELECT, INSERT ON TABLE public.semantic_cache_entries TO tomato_app")
    op.execute("GRANT UPDATE (embedding, answer, source_tokens, source_cost_inr, created_at, "
               "expires_at) ON public.semantic_cache_entries TO tomato_app")


def downgrade():
    op.drop_table("semantic_cache_entries")
