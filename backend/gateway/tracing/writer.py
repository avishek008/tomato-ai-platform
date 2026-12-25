"""Best-effort PostgreSQL trace sink. Never borrow a request's database session."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass

from .pipeline import TracePipeline


@dataclass(slots=True)
class WriterStats:
    committed_batches: int = 0
    inserted: int = 0
    duplicates: int = 0
    retries: int = 0


class TraceWriter:
    def __init__(self, sessions, insert=None):
        if insert is None:
            from .repository import insert_batch
            insert = insert_batch
        self.sessions = sessions
        self.insert = insert
        self.stats = WriterStats()

    async def __call__(self, events):
        if not events:
            return
        for attempt in range(2):
            try:
                # sessionmaker.begin commits on success and closes the session.
                async with self.sessions.begin() as session:
                    count = await self.insert(session, events)
                break
            except Exception as exc:
                # Only retry serialization failures and deadlocks. The outer
                # pipeline's timeout covers both transactions and the delay.
                original = getattr(exc, "orig", exc)
                state = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
                if attempt or state not in ("40001", "40P01"):
                    raise
                self.stats.retries += 1
                await asyncio.sleep(0.025)
        self.stats.committed_batches += 1
        self.stats.inserted += count
        self.stats.duplicates += len(events) - count


@asynccontextmanager
async def tracing_lifespan(state, sessions, *, insert=None):
    writer = TraceWriter(sessions, insert)
    pipeline = TracePipeline(writer)
    state.trace_pipeline = pipeline
    state.trace_writer_stats = writer.stats
    pipeline.start()
    try:
        yield
    finally:
        await pipeline.close()
