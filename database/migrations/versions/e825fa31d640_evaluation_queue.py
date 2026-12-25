"""Persistent evaluation queue and per-case scores."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "e825fa31d640"
down_revision = "c71a984db302"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evaluation_jobs",
        sa.Column("team_id", sa.Uuid(), primary_key=True),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("prompt_id", sa.Uuid(), nullable=False),
        sa.Column("plan", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["team_id", "prompt_id"], ["prompts.team_id", "prompts.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("team_id", "id", "prompt_id", name="uq_eval_job_prompt"),
        sa.CheckConstraint("jsonb_typeof(plan) = 'object' AND octet_length(plan::text) <= 262144",
                           name="ck_eval_plan"),
        sa.CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND finished_at IS NULL) OR "
            "(status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL) OR "
            "(status IN ('completed','failed') AND started_at IS NOT NULL AND finished_at IS NOT NULL) OR "
            "(status = 'cancelled' AND finished_at IS NOT NULL)", name="ck_eval_state"),
    )
    op.create_table(
        "evaluation_results",
        sa.Column("team_id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), primary_key=True),
        sa.Column("prompt_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("model", sa.String(256), primary_key=True),
        sa.Column("case_key", sa.String(64), primary_key=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["team_id", "job_id", "prompt_id"],
                                ["evaluation_jobs.team_id", "evaluation_jobs.id", "evaluation_jobs.prompt_id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["team_id", "prompt_id", "version"],
                                ["prompt_versions.team_id", "prompt_versions.prompt_id", "prompt_versions.version"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("elapsed_ms >= 0", name="ck_eval_elapsed"),
        sa.CheckConstraint("outcome IN ('pass','mismatch','timeout','error','wrong_model','incomplete','cached')",
                           name="ck_eval_outcome"),
    )

    op.create_index("ix_eval_queue", "evaluation_jobs", ["team_id", "status", "created_at", "id"])
    tables = "public.evaluation_jobs, public.evaluation_results"
    op.execute(f"REVOKE ALL ON TABLE {tables} FROM PUBLIC, tomato_app")
    op.execute(f"GRANT SELECT, INSERT ON TABLE {tables} TO tomato_app")
    op.execute("GRANT UPDATE (status, started_at, finished_at) ON public.evaluation_jobs TO tomato_app")


def downgrade():
    op.drop_table("evaluation_results")
    op.drop_table("evaluation_jobs")
