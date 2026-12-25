import asyncio
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from backend.gateway.tracing.events import RequestTrace
from backend.gateway.tracing.writer import TraceWriter, tracing_lifespan


def event():
    return RequestTrace(team_id=uuid4(), api_key_id=uuid4(), request_id=uuid4(),
                        outcome="success", http_status=200, duration_ms=42)


class Sessions:
    def __init__(self):
        self.opened = []
        self.commits = 0
        self.rollbacks = 0
        self.commit_error = None

    @asynccontextmanager
    async def begin(self):
        self.opened.append(object())
        try:
            yield self.opened[-1]
            if self.commit_error:
                raise self.commit_error
            self.commits += 1
        except BaseException:
            self.rollbacks += 1
            raise


class TestWriter(unittest.IsolatedAsyncioTestCase):
    async def test_empty(self):
        db = Sessions()
        writer = TraceWriter(db, AsyncMock())
        await writer(())
        self.assertEqual(db.opened, [])

    async def test_replay(self):
        db = Sessions()
        writer = TraceWriter(db, AsyncMock(side_effect=[1, 0]))
        item = event()
        await writer((item,))
        await writer((item,))
        self.assertEqual(db.commits, 2)
        self.assertIsNot(db.opened[0], db.opened[1])
        self.assertEqual((writer.stats.inserted, writer.stats.duplicates), (1, 1))

    async def test_commit_error(self):
        db = Sessions()
        db.commit_error = RuntimeError()
        writer = TraceWriter(db, AsyncMock(return_value=1))
        with self.assertRaises(RuntimeError):
            await writer((event(),))
        self.assertEqual(writer.stats.inserted, 0)
        self.assertEqual(writer.stats.committed_batches, 0)

    async def test_transient_retry(self):
        for state in ("40001", "40P01"):
            db = Sessions()
            error = RuntimeError()
            error.orig = SimpleNamespace(sqlstate=state)
            writer = TraceWriter(db, AsyncMock(side_effect=[error, 1]))
            await writer((event(),))
            self.assertEqual((db.rollbacks, db.commits), (1, 1))
            self.assertIsNot(db.opened[0], db.opened[1])
            self.assertEqual(writer.stats.retries, 1)

    async def test_retry_bound(self):
        db = Sessions()
        error = RuntimeError()
        error.pgcode = "40001"
        writer = TraceWriter(db, AsyncMock(side_effect=error))
        with self.assertRaises(RuntimeError):
            await writer((event(),))
        self.assertEqual(db.rollbacks, 2)
        self.assertEqual(writer.stats.retries, 1)

    async def test_cancellation(self):
        db = Sessions()
        writer = TraceWriter(db, AsyncMock(side_effect=asyncio.CancelledError()))
        with self.assertRaises(asyncio.CancelledError):
            await writer((event(),))
        self.assertEqual(db.rollbacks, 1)
        self.assertEqual(writer.stats.retries, 0)

    async def test_shutdown_drain(self):
        state, db = SimpleNamespace(), Sessions()
        async with tracing_lifespan(state, db, insert=AsyncMock(return_value=1)):
            self.assertTrue(state.trace_pipeline.offer(event()))
        self.assertEqual(state.trace_writer_stats.inserted, 1)
        self.assertFalse(state.trace_pipeline.offer(event()))

    async def test_bad_batch(self):
        state, db = SimpleNamespace(), Sessions()
        async with tracing_lifespan(state, db, insert=AsyncMock(side_effect=ValueError())):
            state.trace_pipeline.offer(event())
        self.assertEqual(state.trace_pipeline.stats.failed, 1)
        self.assertEqual(state.trace_writer_stats.committed_batches, 0)
        self.assertEqual(db.rollbacks, 1)
