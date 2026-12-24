import asyncio
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from pydantic import ValidationError

from backend.gateway.tracing.events import RequestTrace
from backend.gateway.tracing.pipeline import TracePipeline


def event(**changes):
    values = dict(request_id=uuid4(), team_id=uuid4(), api_key_id=uuid4(),
                  duration_ms=40, outcome="success", http_status=200)
    return RequestTrace(**(values | changes))


class TestEvents(unittest.TestCase):
    def test_no_free_form_data(self):
        for name in ("api_key", "messages", "prompt", "answer", "exception", "provider"):
            with self.assertRaises(ValidationError):
                event(**{name: "private-content"})

    def test_frozen(self):
        item = event()
        with self.assertRaises(ValidationError):
            item.cache = "HIT"
        self.assertEqual(item, RequestTrace.model_validate_json(item.model_dump_json()))

    def test_invalid(self):
        for data in (dict(http_status=600), dict(duration_ms=-1), dict(attempts=True)):
            with self.assertRaises(ValidationError):
                event(**data)

    def test_limits(self):
        for data in (dict(capacity=0), dict(batch_size=-1), dict(write_timeout=float("nan"))):
            with self.assertRaises(ValueError):
                TracePipeline(AsyncMock(), **data)


class TestDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_batch_order(self):
        sink = AsyncMock()
        p = TracePipeline(sink, batch_size=2)
        p.start()
        items = [event() for _ in range(5)]
        for item in items:
            self.assertTrue(p.offer(item))
        await p.close()
        self.assertEqual([c.args[0] for c in sink.await_args_list],
                         [tuple(items[:2]), tuple(items[2:4]), tuple(items[4:])])
        self.assertEqual(p.stats.written, 5)

    async def test_slow_sink(self):
        entered, resume = asyncio.Event(), asyncio.Event()

        async def slow(batch):
            entered.set()
            await resume.wait()

        p = TracePipeline(slow, capacity=1)
        p.start()
        self.assertTrue(p.offer(event()))
        await asyncio.wait_for(entered.wait(), 1)
        self.assertTrue(p.offer(event()))
        self.assertFalse(p.offer(event()))
        self.assertEqual(p.stats.dropped_full, 1)
        resume.set()
        await p.close()
        self.assertEqual(p.stats.written, 2)

    async def test_failure_recovery(self):
        p = TracePipeline(AsyncMock(side_effect=[RuntimeError(), None]), batch_size=1)
        p.start()
        p.offer(event())
        p.offer(event())
        await p.close()
        self.assertEqual((p.stats.failed, p.stats.written), (1, 1))

    async def test_timeout(self):
        async def stuck(batch):
            await asyncio.Event().wait()

        p = TracePipeline(stuck, write_timeout=0.01)
        p.start()
        p.offer(event())
        await p.close()
        self.assertEqual(p.stats.failed, 1)

    async def test_shutdown(self):
        entered = asyncio.Event()

        async def stuck(batch):
            entered.set()
            await asyncio.Event().wait()

        p = TracePipeline(stuck, batch_size=1)
        p.start()
        for _ in range(3):
            p.offer(event())
        await asyncio.wait_for(entered.wait(), 1)
        await p.close(timeout=0)
        self.assertEqual(p.stats.abandoned, 3)
        self.assertEqual(p.stats.accepted, 3)

    async def test_lifecycle(self):
        p = TracePipeline(AsyncMock())
        self.assertFalse(p.offer(event()))
        p.start()
        with self.assertRaises(RuntimeError):
            p.start()
        await p.close()
        await p.close()
        self.assertFalse(p.offer(event()))
        self.assertEqual(p.stats.dropped_inactive, 2)
