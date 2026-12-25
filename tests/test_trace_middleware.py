import asyncio
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from backend.gateway.tracing.middleware import TraceMiddleware, bind_trace, stream_failed


class TestTracing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pipeline = Mock()
        self.scope = dict(type="http", app=Obj(state=Obj(trace_pipeline=self.pipeline)))
        self.budget = Obj(request_id=uuid4(), attempt_number=2,
                          tenant=Obj(team_id=uuid4(), api_key_id=uuid4()))
        self.send = AsyncMock()
        self.receive = AsyncMock(return_value={"type": "http.disconnect"})

    def trace(self):
        self.pipeline.offer.assert_called_once()
        return self.pipeline.offer.call_args.args[0]

    async def run_case(self, status=200, mode="normal", headers=()):
        async def app(scope, receive, send):
            if mode != "unbound":
                bind_trace(scope, self.budget, mode == "sse")
            if mode == "crash":
                raise RuntimeError()
            await send(dict(type="http.response.start", status=status, headers=list(headers)))
            await send(dict(type="http.response.body", body=b"secret", more_body=True))
            if mode == "cancel":
                raise asyncio.CancelledError()
            if mode == "disconnect":
                await receive()
                return
            if mode == "sse":
                stream_failed(scope)
            await send(dict(type="http.response.body", body=b""))
        await TraceMiddleware(app)(self.scope, self.receive, self.send)

    async def test_success(self):
        await self.run_case(headers=[(b"X-Tomato-Provider", b"groq"),
                                     (b"x-tomato-fallback", b"true")])
        event = self.trace()
        self.assertEqual((event.outcome, event.provider, event.attempts), ("success", "groq", 2))
        self.assertTrue(event.fallback)
        self.assertNotIn("secret", event.model_dump_json())

    async def test_rejection(self):
        await self.run_case(429, headers=[(b"retry-after", b"3")])
        self.assertEqual(self.trace().outcome, "rejected")
        headers = dict(self.send.await_args_list[0].args[0]["headers"])
        self.assertEqual(headers[b"retry-after"], b"3")
        self.assertEqual(headers[b"x-tomato-request-id"], str(self.budget.request_id).encode())

    async def test_cache_hit(self):
        self.budget.attempt_number = 0
        await self.run_case(headers=[(b"x-tomato-cache", b"HIT")])
        event = self.trace()
        self.assertEqual((event.cache, event.attempts), ("HIT", 0))

    async def test_provider_failure(self):
        await self.run_case(503)
        self.assertEqual(self.trace().outcome, "error")

    async def test_sse_failure(self):
        await self.run_case(mode="sse")
        event = self.trace()
        self.assertEqual((event.outcome, event.http_status, event.streaming), ("error", 200, True))

    async def test_disconnect(self):
        await self.run_case(mode="disconnect")
        self.assertEqual(self.trace().outcome, "cancelled")

    async def test_cancel_propagates(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.run_case(mode="cancel")
        self.assertEqual(self.trace().outcome, "cancelled")

    async def test_send_failure(self):
        self.send.side_effect = BrokenPipeError()
        with self.assertRaises(BrokenPipeError):
            await self.run_case()
        self.assertEqual(self.trace().outcome, "cancelled")

    async def test_crash(self):
        with self.assertRaises(RuntimeError):
            await self.run_case(mode="crash")
        event = self.trace()
        self.assertEqual((event.outcome, event.http_status), ("error", None))

    async def test_unbound(self):
        await self.run_case(401, "unbound")
        self.pipeline.offer.assert_not_called()

    async def test_submission_failure(self):
        self.pipeline.offer.side_effect = RuntimeError("secret")
        with self.assertLogs("backend.gateway.tracing.middleware") as logs:
            await self.run_case()
        self.assertNotIn("secret", str(logs.output))
        self.assertEqual(self.send.await_count, 3)
