import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

import httpx

from backend.refund_agent.agent import ProtocolError, run
from backend.refund_agent.ledger import eligible, resolve
from backend.gateway.providers.mock_refund import demo_turn


class TestRefund(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"test.sqlite3"
        self.calls = []

    def exercise(self, order="ORD-1001", reason="damaged", change=None):
        def send(req):
            self.assertEqual(str(req.url), "http://127.0.0.1:8000/v1/chat/completions")
            self.assertEqual(req.headers["Authorization"], "Bearer tm_demo")
            self.assertEqual(req.headers["X-Tomato-Evaluation"], "mock")
            data = json.loads(req.content, object_hook=lambda d: SimpleNamespace(**d))
            self.calls.append(data)
            if len(data.messages)>2:
                self.assertEqual(data.messages[-1].tool_call_id,data.messages[-2].tool_calls[0].id)
            msg = demo_turn(data)
            if change:
                change(msg)
            choice = dict(message={"role":"assistant", **msg},
                          finish_reason="tool_calls" if "tool_calls" in msg else "stop")
            return httpx.Response(200, json={"model":"mock-model","choices":[choice]},
                                  headers={"X-Tomato-Request-ID":str(uuid4())})
        with httpx.Client(transport=httpx.MockTransport(send)) as client:
            return run(client,"tm_demo",order,reason,self.path)

    def test_success(self):
        result = self.exercise()
        self.assertTrue(result["model_confirmed"])
        self.assertEqual(result["tools"],["get_order","issue_refund"])
        self.assertEqual(result["status"],"simulated_refund")
        self.assertEqual(result["amount_paise"],150000)
        self.assertEqual(len(set(result["request_ids"])),3)

    def test_replay(self):
        self.exercise()
        self.assertEqual(self.exercise()["status"],"already_refunded")

    def test_parallel(self):
        with ThreadPoolExecutor(4) as pool:
            states=list(pool.map(lambda _:resolve(self.path,"ORD-1001","damaged")["status"],range(8)))
        self.assertEqual(states.count("simulated_refund"),1)
        self.assertEqual(states.count("already_refunded"),7)

    def test_expired(self):
        result=self.exercise("ORD-1002")
        self.assertEqual(result["status"],"denied")
        self.assertEqual(result["tools"],["get_order"])
        self.assertFalse(self.path.exists())

    def test_policy(self):
        self.assertTrue(eligible("ORD-1005","wrong_item"))
        self.assertTrue(eligible("ORD-1003","cancelled"))
        self.assertFalse(eligible("ORD-1004","damaged"))
        self.assertFalse(eligible("ORD-1001","changed_mind"))
        self.assertFalse(eligible("missing","damaged"))

    def test_bad_arguments(self):
        for args in ('{"order_id":"ORD-1003"}','{"order_id":"ORD-1001","amount":5}',
                     '{"order_id":"ORD-1001","order_id":"ORD-1001"}'):
            def change(msg):
                msg["tool_calls"][0]["function"]["arguments"]=args
            with self.assertRaises(ProtocolError):
                self.exercise(change=change)
        self.assertFalse(self.path.exists())

    def test_wrong_sequence(self):
        def change(msg):
            msg["tool_calls"][0]["function"]["name"]="issue_refund"
        with self.assertRaises(ProtocolError):
            self.exercise(change=change)
        self.assertFalse(self.path.exists())

    def test_reused_id(self):
        def change(msg):
            msg["tool_calls"][0]["id"]="repeated"
        with self.assertRaises(ProtocolError):
            self.exercise(change=change)
        self.assertFalse(self.path.exists())

    def test_lost_response(self):
        def change(msg):
            if "content" in msg:
                raise httpx.ReadTimeout("lost")
        result=self.exercise(change=change)
        self.assertFalse(result["model_confirmed"])
        self.assertEqual(result["status"],"simulated_refund")
        self.assertEqual(self.exercise()["status"],"already_refunded")

    def test_normal_mock_unaffected(self):
        self.assertIsNone(demo_turn(SimpleNamespace(messages=[SimpleNamespace(role="user")]*2)))

    def test_bad_input(self):
        with self.assertRaises(ProtocolError):
            self.exercise("unknown")
        self.assertEqual(self.calls,[])
