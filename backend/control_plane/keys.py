"""Local administrator key management. Preserve identities referenced by the ledger."""
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from backend.shared.database import get_db
from backend.shared.models import APIKey, Team
from backend.shared.security import generate_api_key, get_api_key_prefix, hash_api_key
from .key_schemas import IssuedKey, KeyName, KeyPage, KeyView

router = APIRouter(prefix="/api/admin/teams/{team_id}/keys")


@asynccontextmanager
async def _mutation(db, team_id, *, issuing=False):
    try:
        async with db.begin():
            team = await db.scalar(select(Team).where(Team.id == team_id)
                                   .with_for_update(nowait=True))
            if team is None:
                raise HTTPException(404, "Team not found")
            if issuing and not team.is_active:
                raise HTTPException(409, detail={"code": "team_suspended"})
            yield
    except DBAPIError as exc:
        state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
        if state == "55P03":
            raise HTTPException(409, detail={"code": "team_busy"},
                                headers={"Retry-After": "1"}) from None
        raise


async def _locked_key(db, team_id, key_id):
    key = await db.scalar(select(APIKey).where(
        APIKey.team_id == team_id, APIKey.id == key_id
    ).with_for_update(nowait=True))
    if key is None:
        raise HTTPException(404, "Key not found")
    return key


async def _issue(db, team_id, name):
    raw = generate_api_key()
    key = APIKey(team_id=team_id, name=name, key_prefix=get_api_key_prefix(raw),
                 key_hash=hash_api_key(raw), is_active=True)
    db.add(key)
    await db.flush()
    await db.refresh(key)
    return IssuedKey(key=KeyView.model_validate(key), api_key=raw)


@router.post("", status_code=201)
async def issue(team_id: UUID, payload: KeyName, db=Depends(get_db)) -> IssuedKey:
    async with _mutation(db, team_id, issuing=True):
        return await _issue(db, team_id, payload.name)


@router.get("")
async def list_keys(team_id: UUID, active: bool | None = None,
                    limit: int = Query(25, ge=1, le=100), cursor: UUID | None = None,
                    db=Depends(get_db)) -> KeyPage:
    async with db.begin():
        if await db.get(Team, team_id) is None:
            raise HTTPException(404, "Team not found")
        stmt = select(APIKey.id, APIKey.team_id, APIKey.name, APIKey.key_prefix,
                      APIKey.is_active, APIKey.created_at, APIKey.last_used_at).where(
            APIKey.team_id == team_id)
        if active is not None:
            stmt = stmt.where(APIKey.is_active.is_(active))
        if cursor is not None:
            stmt = stmt.where(APIKey.id > cursor)
        rows = (await db.execute(stmt.order_by(APIKey.id).limit(limit + 1))).mappings().all()
        items = [KeyView.model_validate(dict(row)) for row in rows[:limit]]
        return KeyPage(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.patch("/{key_id}")
async def rename(team_id: UUID, key_id: UUID, payload: KeyName, db=Depends(get_db)) -> KeyView:
    async with _mutation(db, team_id):
        key = await _locked_key(db, team_id, key_id)
        key.name = payload.name
        await db.flush()
        return KeyView.model_validate(key)


@router.post("/{key_id}/revoke")
async def revoke(team_id: UUID, key_id: UUID, db=Depends(get_db)) -> KeyView:
    async with _mutation(db, team_id):
        key = await _locked_key(db, team_id, key_id)
        key.is_active = False
        await db.flush()
        return KeyView.model_validate(key)


@router.post("/{key_id}/rotate", status_code=201)
async def rotate(team_id: UUID, key_id: UUID, db=Depends(get_db)) -> IssuedKey:
    async with _mutation(db, team_id, issuing=True):
        old = await _locked_key(db, team_id, key_id)
        if not old.is_active:
            raise HTTPException(409, detail={"code": "key_inactive"})
        old.is_active = False
        await db.flush()
        return await _issue(db, team_id, old.name)
