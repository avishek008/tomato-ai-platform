"""Exercise the actual ASGI middleware and queue with a synthetic endpoint."""
import asyncio
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from backend.gateway.tracing.middleware import TraceMiddleware, bind_trace
from backend.gateway.tracing.pipeline import TracePipeline


async def endpoint(scope, receive, send):
    bind_trace(scope, scope["budget"], False)
    await send({"type": "http.response.start", "status": 200, "headers": [
        (b"x-tomato-provider", b"mock-primary"),
    ]})
    await send({"type": "http.response.body", "body": b"ok"})


class TestPressure(IsolatedAsyncioTestCase):
    def setUp(self):
        self.tenant = SimpleNamespace(team_id=uuid4(), api_key_id=uuid4())
        self.app = SimpleNamespace(state=SimpleNamespace())
        self.traced = TraceMiddleware(endpoint)

    def start(self, sink, **options):
        p = TracePipeline(sink, **options)
        self.app.state.trace_pipeline = p
        p.start()
        self.addAsyncCleanup(p.close, timeout=0)
        return p

    async def call(self, target=None):
        budget = SimpleNamespace(tenant=self.tenant, request_id=uuid4(), attempt_number=1)
        out = []

        async def send(message):
            out.append(message)

        start = perf_counter_ns()
        await (target or self.traced)({"app": self.app, "type": "http", "budget": budget},
                                     None, send)
        elapsed = (perf_counter_ns() - start) / 1000
        self.assertEqual(out[0]["status"], 200)
        self.assertEqual(out[1]["body"], b"ok")
        return elapsed

    async def test_stalled_writer_and_overflow(self):
        entered, release = asyncio.Event(), asyncio.Event()
        seen = []

        async def stalled(batch):
            entered.set()
            await release.wait()
            seen.extend(e.request_id for e in batch)

        p = self.start(stalled, capacity=4, batch_size=2, write_timeout=10)
        try:
            await self.call()
            await asyncio.wait_for(entered.wait(), 2)
            async with asyncio.timeout(3):
                await asyncio.gather(*(self.call() for _ in range(40)))
            self.assertFalse(release.is_set())
            self.assertEqual((p.stats.accepted, p.stats.dropped_full), (5, 36))
            self.assertEqual(p.stats.written, 0)
        finally:
            release.set()
            await p.close()
        self.assertEqual(len(set(seen)), 5)
        self.assertEqual(p.stats.written, 5)
        print("Blocked writer: 41 HTTP successes, 5 traces saved in memory, 36 dropped")

    async def test_timeout_then_recovery(self):
        calls = []

        async def sink(batch):
            calls.append(batch)
            if len(calls) == 1:
                await asyncio.Event().wait()

        p = self.start(sink, batch_size=1, write_timeout=0.03)
        await self.call()
        await self.call()
        await p.close()
        self.assertEqual((p.stats.failed, p.stats.written), (1, 1))

    async def test_outage(self):
        async def outage(batch):
            raise RuntimeError("simulated storage outage")

        p = self.start(outage, batch_size=4)
        await asyncio.gather(*(self.call() for _ in range(20)))
        await p.close()
        self.assertEqual(p.stats.failed, 20)
        self.assertEqual(p.stats.written, 0)

    async def test_middleware_cost(self):
        async def discard(batch):
            pass

        p = self.start(discard, capacity=512, batch_size=32)
        baseline, traced = [], []
        for i in range(1100):
            pair = [(endpoint, baseline), (self.traced, traced)]
            if i % 2:
                pair.reverse()
            for target, samples in pair:
                duration = await self.call(target)
                if i >= 100:
                    samples.append(duration)
            if i % 16 == 15:
                await asyncio.sleep(0)
        await p.close()
        self.assertEqual(p.stats.written, 1100)
        self.assertEqual(p.stats.dropped_full, 0)
        for name, samples in [("Bare ASGI", baseline), ("Trace + enqueue", traced)]:
            print(f"{name}: n={len(samples)} median={median(samples):.2f} us "
                  f"p95={sorted(samples)[949]:.2f} us")
        print(f"Difference of medians: {median(traced)-median(baseline):.2f} us")
