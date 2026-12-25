import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

import httpx
from backend.gateway.providers.mock_refund import demo_turn
from backend.refund_agent.web import ORIGIN, create_app
from backend.refund_agent.ledger import resolve


class TestWeb(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)/"ledger.sqlite3"
        self.calls = []
        self.code = 200
        app = create_app("tm_private", self.path, httpx.MockTransport(self.gateway))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN)
        self.addAsyncCleanup(self.client.aclose)

    def gateway(self, request):
        self.assertEqual(request.headers["Authorization"], "Bearer tm_private")
        self.assertEqual(request.headers["X-Tomato-Evaluation"], "mock")
        self.assertEqual(str(request.url), "http://127.0.0.1:8000/v1/chat/completions")
        self.calls.append(request)
        if self.code != 200:
            return httpx.Response(self.code, text="tm_private")
        data = json.loads(request.content, object_hook=lambda d: SimpleNamespace(**d))
        message = demo_turn(data)
        reason = "tool_calls" if "tool_calls" in message else "stop"
        choice = dict(message=dict(role="assistant", **message), finish_reason=reason)
        return httpx.Response(200, json=dict(choices=[choice],model="mock-model"),
                              headers={"X-Tomato-Request-ID":str(uuid4())})

    async def submit(self, order="ORD-1005", reason="damaged", **extra):
        return await self.client.post("/refund", json=dict(order=order,reason=reason,**extra),
                                      headers={"Origin":ORIGIN,"X-Tomato-Demo":"refund"})

    async def test_static(self):
        for url in ("/","/app.js","/app.css","/orders"):
            r = await self.client.get(url)
            self.assertEqual(r.status_code,200)
            self.assertNotIn("tm_private",r.text)
            self.assertEqual(r.headers["cache-control"],"no-store")

    async def test_boundary(self):
        data = (await self.submit()).json()
        self.assertEqual(data["new_refund_paise"],50000)
        self.assertEqual(len(data["request_ids"]),3)
        self.assertTrue(data["model_confirmed"])

    async def test_prior_cli_refund(self):
        resolve(self.path,"ORD-1001","damaged")
        data = (await self.submit("ORD-1001")).json()
        self.assertEqual(data["status"],"already_refunded")
        self.assertEqual(data["amount_paise"],150000)
        self.assertEqual(data["new_refund_paise"],0)

    async def test_denied(self):
        data = (await self.submit("ORD-1002")).json()
        self.assertEqual(data["status"],"denied")
        self.assertEqual(len(self.calls),2)
        self.assertFalse(self.path.exists())

    async def test_invalid(self):
        self.assertEqual((await self.submit(amount=100)).status_code,422)
        self.assertEqual((await self.submit("unknown")).status_code,422)
        self.assertEqual((await self.submit(reason="other")).status_code,422)
        self.assertFalse(self.calls)

    async def test_origin(self):
        for headers in ({},{"Origin":"https://example.org","X-Tomato-Demo":"refund"},
                        {"Origin":ORIGIN,"X-Tomato-Demo":"refund","Host":"example.org"}):
            self.assertEqual((await self.client.post("/refund",headers=headers)).status_code,403)
        self.assertFalse(self.calls)

    async def test_error(self):
        self.code = 401
        r = await self.submit()
        self.assertEqual(r.status_code,502)
        self.assertNotIn("tm_private",r.text)
        self.assertFalse(self.path.exists())
