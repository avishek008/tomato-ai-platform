"""Synthetic gateway replies exercise live-mode orchestration without credentials."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

import httpx

from backend.refund_agent import agent


class TestLiveTurns(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "refund.sqlite3"

    def exercise(self, order="ORD-1001", failure=None, model="auto"):
        self.calls = []

        def send(request):
            self.assertEqual(str(request.url), agent.URL)
            self.assertNotIn("X-Tomato-Evaluation", request.headers)
            body = json.loads(request.content)
            self.calls.append(body)
            self.assertEqual(body["model"], model)
            messages = body["messages"]
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            self.assertNotIn("tool_calls", messages[0])
            context = json.loads(messages[1]["content"])
            headers = {"X-Tomato-Request-ID": str(uuid4())}
            if "tools" in body:
                self.assertEqual(len(body["tools"]), 1)
                name = body["tools"][0]["function"]["name"]
                self.assertEqual(body["tool_choice"], "required")
                if len(self.calls) == 1:
                    self.assertEqual(name, "get_order")
                else:
                    self.assertEqual(name, "issue_refund")
                    self.assertEqual(context, {"order": agent.lookup(order), "reason": "damaged"})
                    if failure == "reject":
                        return httpx.Response(400, headers=headers)
                args = {"order_id": order}
                if failure == "tamper" and name == "issue_refund":
                    args["order_id"] = "ORD-1003"
                call = dict(id="call_" + name, type="function",
                            function=dict(name=name, arguments=json.dumps(args)))
                message = dict(role="assistant", tool_calls=[call])
                finish = "tool_calls"
            else:
                self.assertNotIn("tool_choice", body)
                if failure == "lost":
                    raise httpx.ReadTimeout("lost final confirmation")
                message = dict(role="assistant", content=context["status"])
                finish = "stop"
            choice = dict(message=message, finish_reason=finish)
            return httpx.Response(200, headers=headers, json={"choices": [choice]})

        with httpx.Client(transport=httpx.MockTransport(send)) as client:
            return agent.run(client, "tm_demo", order, "damaged", self.path,
                             live=True, live_model=model)

    def test_approved_and_replayed(self):
        result = self.exercise(model="openai/gpt-oss-20b")
        self.assertEqual(result["tools"], ["get_order", "issue_refund"])
        self.assertEqual(result["status"], "simulated_refund")
        self.assertTrue(result["model_confirmed"])
        self.assertEqual(len(set(result["request_ids"])), 3)
        self.assertEqual(self.exercise()["status"], "already_refunded")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT amount_paise FROM refunds").fetchall(), [(150000,)])

    def test_expired(self):
        result = self.exercise("ORD-1002")
        self.assertEqual(result["tools"], ["get_order"])
        self.assertEqual(result["status"], "denied")
        self.assertTrue(result["model_confirmed"])
        self.assertFalse(self.path.exists())

    def test_rejection_before_write(self):
        with self.assertRaises(httpx.HTTPStatusError):
            self.exercise(failure="reject")
        self.assertFalse(self.path.exists())

    def test_changed_order_before_write(self):
        with self.assertRaises(agent.ProtocolError):
            self.exercise(failure="tamper")
        self.assertFalse(self.path.exists())

    def test_lost_confirmation(self):
        result = self.exercise(failure="lost")
        self.assertFalse(result["model_confirmed"])
        self.assertEqual(result["status"], "simulated_refund")
        self.assertEqual(self.exercise()["status"], "already_refunded")
