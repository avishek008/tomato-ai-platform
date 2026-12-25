"""Create team prompt definitions, immutable revisions and current releases."""
from alembic import op
import sqlalchemy as sa

revision = "c71a984db302"
down_revision = "83db9e620cf1"
branch_labels = None
depends_on = None


def _timestamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade():
    op.create_table(
        "prompts",
        sa.Column("team_id", sa.Uuid(), sa.ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slug", sa.String(64), nullable=False),
        _timestamp("created_at"),
        sa.UniqueConstraint("team_id", "slug", name="uq_prompts_team_slug"),
        sa.CheckConstraint("slug ~ '^[a-z][a-z0-9_-]{0,63}$'", name="ck_prompt_slug"),
    )
    op.create_table(
        "prompt_versions",
        sa.Column("team_id", sa.Uuid(), primary_key=True),
        sa.Column("prompt_id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("system_template", sa.Text(), nullable=False),
        sa.Column("user_template", sa.Text(), nullable=False),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(["team_id", "prompt_id"], ["prompts.team_id", "prompts.id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("version >= 1", name="ck_prompt_version"),
        sa.CheckConstraint("char_length(user_template) BETWEEN 1 AND 16384 AND "
                           "char_length(system_template) <= 16384", name="ck_prompt_size"),
    )
    op.create_table(
        "prompt_releases",
        sa.Column("team_id", sa.Uuid(), primary_key=True),
        sa.Column("prompt_id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(["team_id", "prompt_id", "version"],
                                ["prompt_versions.team_id", "prompt_versions.prompt_id",
                                 "prompt_versions.version"], ondelete="CASCADE"),
    )
    tables = "public.prompts, public.prompt_versions, public.prompt_releases"
    op.execute(f"REVOKE ALL ON TABLE {tables} FROM PUBLIC, tomato_app")
    op.execute(f"GRANT SELECT, INSERT ON TABLE {tables} TO tomato_app")
    op.execute("GRANT UPDATE (version, updated_at) ON public.prompt_releases TO tomato_app")


def downgrade():
    op.drop_table("prompt_releases")
    op.drop_table("prompt_versions")
    op.drop_table("prompts")
