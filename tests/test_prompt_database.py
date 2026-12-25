from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError

from backend.shared.models import Prompt, PromptRelease, PromptVersion, Team

pytestmark = pytest.mark.anyio


async def team(db):
    return await db.scalar(insert(Team).values(
        name=f"prompt-{uuid4().hex[:12]}", rpm=60, budget_inr=Decimal("500"),
        routing_policy="cheapest", blocked_topics=[], is_active=True,
    ).returning(Team.id))


async def create(db):
    tid = await team(db)
    pid = await db.scalar(insert(Prompt).values(team_id=tid, slug="refund").returning(Prompt.id))
    return dict(team_id=tid, prompt_id=pid)


def revision(key, version=1):
    return insert(PromptVersion).values(**key, version=version, system_template="",
                                        user_template=f"Revision {version}")


async def rejected(db, statement):
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(statement)


async def test_slug_scope(db_connection):
    db = db_connection
    key = await create(db)
    await create(db)
    await rejected(db, insert(Prompt).values(team_id=key["team_id"], slug="refund"))
    await rejected(db, insert(Prompt).values(team_id=key["team_id"], slug="Bad Name"))


async def test_tenant_reference(db_connection):
    db = db_connection
    key = await create(db)
    await db.execute(revision(key))
    other = dict(key, team_id=await team(db))
    await rejected(db, revision(other))
    await rejected(db, insert(PromptRelease).values(**other, version=1))


async def test_version_constraints(db_connection):
    db = db_connection
    key = await create(db)
    await db.execute(revision(key))
    await rejected(db, revision(key))
    await rejected(db, revision(key, 0))
    await rejected(db, revision(key, 2).values(user_template=""))


async def test_release_requires_revision(db_connection):
    db = db_connection
    key = await create(db)
    await db.execute(revision(key))
    await rejected(db, insert(PromptRelease).values(**key, version=2))


async def test_rollback_keeps_history(db_connection):
    db = db_connection
    key = await create(db)
    for version in (1, 2):
        await db.execute(revision(key, version))
    await db.execute(insert(PromptRelease).values(**key, version=2))
    await db.execute(update(PromptRelease).filter_by(**key).values(version=1))
    assert await db.scalar(select(PromptRelease.version).filter_by(**key)) == 1
    rows = await db.scalars(select(PromptVersion.user_template).filter_by(**key)
                            .order_by(PromptVersion.version))
    assert rows.all() == ["Revision 1", "Revision 2"]


async def test_app_permissions(db_connection):
    ok = await db_connection.scalar(text("""
        SELECT NOT has_any_column_privilege('tomato_app','public.prompt_versions','UPDATE')
           AND NOT has_table_privilege('tomato_app','public.prompt_versions','DELETE')
           AND NOT has_column_privilege('tomato_app','public.prompt_releases','team_id','UPDATE')
           AND has_column_privilege('tomato_app','public.prompt_releases','version','UPDATE')
    """))
    assert ok
