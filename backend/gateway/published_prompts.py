"""Resolve an active version once, before sanitization and provider selection."""
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.control_plane.prompt_templates import TemplateError, render
from backend.gateway.schemas import ChatCompletionRequest
from backend.shared.models import Prompt, PromptRelease, PromptVersion


class PromptRun(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    values: dict[str, str] = Field(default_factory=dict, max_length=32)
    model: str = Field(default="auto", min_length=1, max_length=256)
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=512, ge=1, le=2147483647)
    stream: bool = False


async def resolve_prompt(session, team_id, slug, run):
    # Each join includes the tenant key.
    query = (select(PromptVersion).select_from(Prompt)
             .join(PromptRelease, (PromptRelease.team_id == Prompt.team_id) &
                   (PromptRelease.prompt_id == Prompt.id))
             .join(PromptVersion, (PromptVersion.team_id == PromptRelease.team_id) &
                   (PromptVersion.prompt_id == PromptRelease.prompt_id) &
                   (PromptVersion.version == PromptRelease.version))
             .where(Prompt.team_id == team_id, Prompt.slug == slug))
    try:
        async with session.begin():
            row = await session.scalar(query)
            if row is None:
                raise HTTPException(404, detail={"code": "published_prompt_not_found"})
            version, system, user = row.version, row.system_template, row.user_template
    except SQLAlchemyError:
        raise HTTPException(503, detail={"code": "prompt_storage_unavailable"}) from None
    try:
        messages = render(system, user, run.values)
        request = ChatCompletionRequest(messages=messages, **run.model_dump(exclude={"values"}))
    except (TemplateError, ValidationError):
        raise HTTPException(422, detail={"code": "invalid_prompt_values"}) from None
    return request, version
