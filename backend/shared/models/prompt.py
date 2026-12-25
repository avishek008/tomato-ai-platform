"""Team-scoped templates. Only the release pointer can be updated by the app."""
from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Prompt(Base):
    __tablename__ = "prompts"
    __table_args__ = (
        sa.UniqueConstraint("team_id", "slug", name="uq_prompts_team_slug"),
        sa.CheckConstraint("slug ~ '^[a-z][a-z0-9_-]{0,63}$'", name="ck_prompt_slug"),
    )
    team_id: Mapped[UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(sa.String(64))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        sa.ForeignKeyConstraint(["team_id", "prompt_id"], ["prompts.team_id", "prompts.id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("version >= 1", name="ck_prompt_version"),
        sa.CheckConstraint("char_length(user_template) BETWEEN 1 AND 16384 AND "
                           "char_length(system_template) <= 16384", name="ck_prompt_size"),
    )
    team_id: Mapped[UUID] = mapped_column(primary_key=True)
    prompt_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    system_template: Mapped[str] = mapped_column(sa.Text)
    user_template: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class PromptRelease(Base):
    __tablename__ = "prompt_releases"
    __table_args__ = (
        sa.ForeignKeyConstraint(["team_id", "prompt_id", "version"],
                                ["prompt_versions.team_id", "prompt_versions.prompt_id",
                                 "prompt_versions.version"], ondelete="CASCADE"),
    )
    team_id: Mapped[UUID] = mapped_column(primary_key=True)
    prompt_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
