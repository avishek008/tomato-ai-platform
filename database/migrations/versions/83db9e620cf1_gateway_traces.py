"""Create append-only gateway request metadata for the application role."""
from alembic import op
import sqlalchemy as sa

revision = "83db9e620cf1"
down_revision = "6a7f24c98e31"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gateway_traces",
        sa.Column("team_id", sa.Uuid(), sa.ForeignKey("teams.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("request_id", sa.Uuid(), primary_key=True),
        sa.Column("api_key_id", sa.Uuid(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("http_status", sa.Integer()),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(32)),
        sa.Column("cache", sa.String(8)),
        sa.Column("streaming", sa.Boolean(), nullable=False),
        sa.Column("fallback", sa.Boolean(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("duration_ms >= 0 AND attempts >= 0", name="ck_trace_metrics"),
        sa.CheckConstraint("http_status BETWEEN 100 AND 599", name="ck_trace_http"),
        sa.CheckConstraint("outcome IN ('success','rejected','error','cancelled')",
                           name="ck_trace_outcome"),
        sa.CheckConstraint("cache IN ('HIT','MISS','BYPASS')", name="ck_trace_cache"),
        sa.CheckConstraint("provider IN ('groq','gemini','openrouter','mock-primary','mock-secondary')",
                           name="ck_trace_provider"),
    )
    op.create_index("ix_gateway_traces_team_time", "gateway_traces",
                    ["team_id", "ended_at", "request_id"])
    op.execute("REVOKE ALL ON TABLE public.gateway_traces FROM PUBLIC, tomato_app")
    op.execute("GRANT SELECT, INSERT ON TABLE public.gateway_traces TO tomato_app")


def downgrade():
    op.drop_table("gateway_traces")
