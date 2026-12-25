"""Atomic activation. Selecting an earlier revision performs a rollback."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.shared.database import get_db
from backend.shared.models import PromptRelease, PromptVersion

router = APIRouter(prefix="/api/admin/teams/{team_id}/prompts")
Number = Annotated[int, Field(ge=1, le=2147483647)]


class Activate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Number
    expected_active: Number | None


@router.put("/{prompt_id}/release")
async def activate(team_id: UUID, prompt_id: UUID, data: Activate,
                   db: AsyncSession = Depends(get_db)):
    async with db.begin():
        if await db.get(PromptVersion, (team_id, prompt_id, data.version)) is None:
            raise HTTPException(404, "Prompt version not found")
        if data.expected_active is None:
            stmt = insert(PromptRelease).values(
                team_id=team_id, prompt_id=prompt_id, version=data.version
            ).on_conflict_do_nothing(index_elements=["team_id", "prompt_id"])
        else:
            stmt = update(PromptRelease).where(
                PromptRelease.team_id == team_id,
                PromptRelease.prompt_id == prompt_id,
                PromptRelease.version == data.expected_active,
            ).values(version=data.version, updated_at=func.clock_timestamp())
        active = await db.scalar(stmt.returning(PromptRelease.version))
        if active is None:
            raise HTTPException(409, detail={"code": "active_version_conflict"})
        return {"prompt_id": prompt_id, "active_version": active}
