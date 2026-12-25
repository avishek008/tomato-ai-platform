"""Draft management under the authenticated admin app. No inference or publication."""
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.shared.database import get_db
from backend.shared.models import Prompt, PromptRelease, PromptVersion, Team
from .prompt_inputs import CreatePrompt, NewVersion, Preview
from .prompt_templates import TemplateError, render, variables

router = APIRouter(prefix="/api/admin/teams/{team_id}/prompts")
DB = Annotated[AsyncSession, Depends(get_db)]
Version = Annotated[int, Path(ge=1, le=2147483647)]
Limit = Annotated[int, Query(ge=1, le=100)]


async def _team(db, team_id):
    if await db.get(Team, team_id) is None:
        raise HTTPException(404, "Team not found")


async def _prompt(db, team_id, prompt_id):
    item = await db.get(Prompt, (team_id, prompt_id))
    if item is None:
        raise HTTPException(404, "Prompt not found")
    return item


async def _revision(db, team_id, prompt_id, version):
    item = await db.get(PromptVersion, (team_id, prompt_id, version))
    if item is None:
        raise HTTPException(404, "Version not found")
    return item


def _detail(row):
    return dict(prompt_id=row.prompt_id, version=row.version, created_at=row.created_at,
                system_template=row.system_template, user_template=row.user_template,
                variables=variables(row.system_template, row.user_template))


def _latest(team_id, prompt_id):
    return select(func.max(PromptVersion.version)).where(
        PromptVersion.team_id == team_id, PromptVersion.prompt_id == prompt_id)


async def _insert_version(db, team_id, prompt_id, number, data):
    # The composite primary key also arbitrates concurrent saves of the same revision.
    stmt = insert(PromptVersion).values(
        team_id=team_id, prompt_id=prompt_id, version=number,
        system_template=data.system_template, user_template=data.user_template,
    ).on_conflict_do_nothing(index_elements=["team_id", "prompt_id", "version"])
    row = await db.scalar(stmt.returning(PromptVersion))
    if row is None:
        raise HTTPException(409, "Version conflict")
    return _detail(row)


@router.post("", status_code=201)
async def create_prompt(team_id: UUID, data: CreatePrompt, db: DB):
    async with db.begin():
        await _team(db, team_id)
        stmt = insert(Prompt).values(team_id=team_id, id=uuid4(), slug=data.slug)
        pid = await db.scalar(stmt.on_conflict_do_nothing(
            index_elements=["team_id", "slug"]).returning(Prompt.id))
        if pid is None:
            raise HTTPException(409, "Prompt slug already exists")
        first = await _insert_version(db, team_id, pid, 1, data)
        return dict(id=pid, slug=data.slug, latest_version=1, active_version=None, draft=first)


@router.get("")
async def list_prompts(team_id: UUID, db: DB, limit: Limit = 25, cursor: UUID | None = None):
    async with db.begin():
        await _team(db, team_id)
        latest = _latest(Prompt.team_id, Prompt.id).correlate(Prompt).scalar_subquery()
        stmt = select(Prompt.id, Prompt.slug, Prompt.created_at, latest.label("latest_version"),
                      PromptRelease.version.label("active_version")).select_from(Prompt).outerjoin(
            PromptRelease, (Prompt.team_id == PromptRelease.team_id) &
            (Prompt.id == PromptRelease.prompt_id)).where(Prompt.team_id == team_id)
        if cursor is not None:
            stmt = stmt.where(Prompt.id > cursor)
        rows = (await db.execute(stmt.order_by(Prompt.id).limit(limit + 1))).mappings().all()
        return dict(items=[dict(row) for row in rows[:limit]],
                    next_cursor=rows[limit-1]["id"] if len(rows) > limit else None)


@router.get("/{prompt_id}")
async def get_prompt(team_id: UUID, prompt_id: UUID, db: DB):
    async with db.begin():
        item = await _prompt(db, team_id, prompt_id)
        release = await db.get(PromptRelease, (team_id, prompt_id))
        return dict(id=item.id, slug=item.slug, created_at=item.created_at,
                    latest_version=await db.scalar(_latest(team_id, prompt_id)),
                    active_version=release.version if release else None)


@router.post("/{prompt_id}/versions", status_code=201)
async def append_version(team_id: UUID, prompt_id: UUID, data: NewVersion, db: DB):
    async with db.begin():
        await _prompt(db, team_id, prompt_id)
        if await db.scalar(_latest(team_id, prompt_id)) != data.expected_latest:
            raise HTTPException(409, "Version conflict")
        return await _insert_version(db, team_id, prompt_id, data.expected_latest + 1, data)


@router.get("/{prompt_id}/versions")
async def history(team_id: UUID, prompt_id: UUID, db: DB, limit: Limit = 25,
                  cursor: int | None = Query(None, ge=1, le=2147483647)):
    async with db.begin():
        await _prompt(db, team_id, prompt_id)
        stmt = select(PromptVersion.version, PromptVersion.created_at).where(
            PromptVersion.team_id == team_id, PromptVersion.prompt_id == prompt_id)
        if cursor is not None:
            stmt = stmt.where(PromptVersion.version < cursor)
        rows = (await db.execute(stmt.order_by(PromptVersion.version.desc())
                                 .limit(limit + 1))).mappings().all()
        return dict(items=[dict(row) for row in rows[:limit]],
                    next_cursor=rows[limit-1]["version"] if len(rows) > limit else None)


@router.get("/{prompt_id}/versions/{version}")
async def read_version(team_id: UUID, prompt_id: UUID, version: Version, db: DB):
    async with db.begin():
        return _detail(await _revision(db, team_id, prompt_id, version))


@router.post("/{prompt_id}/versions/{version}/preview")
async def preview(team_id: UUID, prompt_id: UUID, version: Version, data: Preview, db: DB):
    async with db.begin():
        row = await _revision(db, team_id, prompt_id, version)
        try:
            messages = render(row.system_template, row.user_template, data.values)
        except TemplateError:
            raise HTTPException(422, "Invalid preview values") from None
        return dict(messages=messages)
