import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from backend.evaluations.eval_gateway import invoke
from backend.evaluations.runner import Case, Plan, Revision, run


class TestAdapter(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rid = uuid4()
        self.tid = uuid4()
        self.pid = uuid4()
        self.plan = Plan(versions=[1], models=["mock-model"],
                         cases=[Case(key="one", values={"q": "sample"}, expected="answer")])
        self.revs = [Revision(self.tid, self.pid, 1, "", "{{q}}")]
        self.headers = {"X-Tomato-Request-ID": str(self.rid), "X-Tomato-Cache": "BYPASS",
                        "X-Tomato-Fallback": "false"}
        self.data = {"model": "mock-model", "choices": [
            {"message": {"content": "answer"}, "finish_reason": "stop"}]}
        self.status = 200
        self.seen = []

    async def check(self, expected):
        def handler(req):
            self.seen.append(req)
            if self.status == 0:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(self.status, json=self.data, headers=self.headers)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                     base_url="http://test") as client:
            rows = await run(self.plan, team_id=self.tid, prompt_id=self.pid, revisions=self.revs,
                             invoke=lambda c: invoke(client, "demo", c, mode="mock"))
        self.assertEqual(rows[0].outcome, expected)
        return rows[0]

    async def test_request(self):
        row = await self.check("pass")
        self.assertEqual(row.request_id, self.rid)
        req, = self.seen
        self.assertEqual(req.url.path, "/v1/chat/completions")
        self.assertEqual(req.headers["Authorization"], "Bearer demo")
        self.assertEqual(req.headers["X-Tomato-Evaluation"], "mock")
        self.assertEqual(json.loads(req.content), dict(model="mock-model", stream=False,
                         messages=[{"role": "user", "content": "sample"}], temperature=0, max_tokens=128))

    async def test_fallback(self):
        self.headers["X-Tomato-Fallback"] = "true"
        await self.check("wrong_model")

    async def test_wrong_model(self):
        self.data["model"] = "other"
        await self.check("wrong_model")

    async def test_cache(self):
        self.headers["X-Tomato-Cache"] = "HIT"
        await self.check("cached")

    async def test_timeout(self):
        self.status = 0
        await self.check("timeout")

    async def test_rejection(self):
        self.status = 429
        await self.check("error")
        self.assertEqual(len(self.seen), 1)

    async def test_missing_id(self):
        self.headers.pop("X-Tomato-Request-ID")
        await self.check("error")

    async def test_stop_before_call(self):
        send = AsyncMock()
        with self.assertRaises(RuntimeError):
            await run(self.plan, team_id=self.tid, prompt_id=self.pid, revisions=self.revs,
                      invoke=send, before_call=AsyncMock(side_effect=RuntimeError()))
        send.assert_not_awaited()
