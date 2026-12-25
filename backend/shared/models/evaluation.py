import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from .base import Base


class EvaluationJob(Base):
    __table__ = sa.Table(
        "evaluation_jobs", Base.metadata,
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


class EvaluationResult(Base):
    __table__ = sa.Table(
        "evaluation_results", Base.metadata,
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


sa.Index("ix_eval_queue", EvaluationJob.team_id, EvaluationJob.status, EvaluationJob.created_at, EvaluationJob.id)
