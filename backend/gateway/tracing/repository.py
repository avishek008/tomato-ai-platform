"""Trace queries. The caller supplies authenticated IDs and owns the transaction."""
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert

from backend.shared.models import APIKey, GatewayTrace
from .events import RequestTrace

table = GatewayTrace.__table__


async def insert_batch(db, events: tuple[RequestTrace, ...]) -> int:
    """Return newly inserted row count. Replays preserve the first event."""
    if not events:
        return 0
    if len(events) > 512:
        raise ValueError("Trace batch exceeds 512 events")
    if any(type(e) is not RequestTrace for e in events):
        raise TypeError("Expected RequestTrace events")
    pairs = {(e.team_id, e.api_key_id) for e in events}
    rows = await db.execute(select(APIKey.team_id, APIKey.id).where(
        tuple_(APIKey.team_id, APIKey.id).in_(list(pairs))
    ))
    if {tuple(row) for row in rows} != pairs:
        raise ValueError("Unknown team and API key combination")
    stmt = insert(table).values([e.model_dump(mode="python") for e in events])
    stmt = stmt.on_conflict_do_nothing(index_elements=["team_id", "request_id"])
    result = await db.execute(stmt.returning(table.c.request_id))
    return len(result.all())


async def get_trace(db, *, team_id: UUID, request_id: UUID) -> RequestTrace | None:
    row = (await db.execute(select(table).where(
        table.c.team_id == team_id, table.c.request_id == request_id
    ))).mappings().one_or_none()
    return None if row is None else RequestTrace.model_validate(dict(row))
