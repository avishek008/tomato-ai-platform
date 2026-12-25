from unittest import TestCase
from uuid import uuid4

import httpx

from scripts.check_gateway_performance import CheckError, describe, measure, reconcile


class TestPerformance(TestCase):
    def setUp(self):
        self.tokens = dict(prompt_tokens=2,completion_tokens=1,total_tokens=3)
        self.a = dict(request_id="r",status="settled",api_key_id="k",attempt_number=1,
                      model="mock-model",provider="mock-primary",actual_inr="0.00005",**self.tokens)
        self.t = dict(request_id="r",outcome="success",http_status=200,provider="mock-primary",
                      cache="BYPASS",streaming=False,fallback=False,attempts=1)
        self.b = dict(used_tokens=3,spent_inr="0.00005",reserved_tokens=0,reserved_inr="0")

    def verify(self):
        reconcile([("r",self.tokens,100)],[self.a],[self.t],self.b,"k")

    def test_rank(self):
        self.assertEqual(describe(range(20,0,-1),2),dict(p50=10,p95=19,maximum=20,rps=10))

    def test_valid(self):
        self.verify()

    def test_wrong_trace(self):
        self.t["request_id"]="different"
        with self.assertRaises(CheckError):
            self.verify()

    def test_unsettled(self):
        self.a["status"]="reserved"
        with self.assertRaises(CheckError):
            self.verify()

    def test_reserved(self):
        self.b["reserved_tokens"]=1
        with self.assertRaises(CheckError):
            self.verify()

    def test_price(self):
        self.b["spent_inr"]=self.a["actual_inr"]="0.01"
        with self.assertRaises(CheckError):
            self.verify()

    def test_wrong_usage(self):
        self.tokens["completion_tokens"]=2
        with self.assertRaises(CheckError):
            self.verify()

    def test_roundtrip(self):
        ids=[]
        def handler(r):
            if r.url.path=="/v1/chat/completions":
                import json
                marker=json.loads(r.content)["messages"][0]["content"]
                self.assertEqual(r.headers["X-Tomato-Evaluation"],"mock")
                rid=str(uuid4())
                ids.append(rid)
                return httpx.Response(200,headers={"X-Tomato-Request-ID":rid,"X-Tomato-Cache":"BYPASS"},
                    json=dict(model="mock-model",usage=self.tokens,
                              choices=[dict(message=dict(content="Mock response: "+marker))]))
            if r.url.path.endswith("/budget"):
                return httpx.Response(200,json=dict(self.b,used_tokens=126,spent_inr="0.0021"))
            row=self.t if r.url.path=="/v1/traces" else self.a
            return httpx.Response(200,json={"items":[dict(row,request_id=x) for x in ids]})
        with httpx.Client(transport=httpx.MockTransport(handler),base_url="http://test") as client:
            from contextlib import redirect_stdout
            from io import StringIO
            with redirect_stdout(StringIO()):
                measure(client,client,"/team",dict(key={"id":"k"},api_key="tm_demo"))
        self.assertEqual(len(ids),42)
