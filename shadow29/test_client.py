import json
import threading
import unittest
import uuid
import httpx
from .client import ShadowClient, TARGETS


class Fake:
    def __init__(self, role, mode="ok"):
        self.role, self.mode = role, mode
        self.calls = []
        self.gate = threading.Event()
        self.started = threading.Event()

    def post(self, path, headers, json):
        self.calls.append(json)
        self.started.set()
        if self.mode == "slow":
            self.gate.wait(3)
        if self.mode == "offline":
            raise TimeoutError()
        provider = TARGETS[self.role][0]
        return httpx.Response(503 if self.mode == "error" else 200, headers={
            "X-Tomato-Request-ID": str(uuid.uuid4()), "X-Tomato-Provider":provider},
            json={"choices":[{"finish_reason":"stop","message":{
                "content":"OTHER" if self.mode == "different" else "OK"}}]})

    def get(self, path, headers):
        p, m = TARGETS[self.role]
        return httpx.Response(200, json=dict(request_id=path.split("/")[-1],
            outcome="success", provider=p, cache="MISS", fallback=self.mode=="fallback",
            accounting="partial" if self.mode=="pending" else "complete",
            settled_tokens=12, settled_inr="0.002407500000",
            route=[dict(provider=p, model=m, status="settled")]))


class ShadowTests(unittest.TestCase):
    def make(self, mode="ok", **kwargs):
        self.a, self.b = Fake(0), Fake(1, mode)
        c = ShadowClient(self.a, self.b, "first", "second", **kwargs)
        self.addCleanup(c.close)
        return c

    def test_disabled(self):
        c=self.make()
        c.chat("hello")
        self.assertFalse(c.close()["pairs"])
        self.assertFalse(self.b.calls)

    def test_privacy_and_limit(self):
        c=self.make(sample=100,limit=1)
        c.chat("a@example.com")
        c.chat("second")
        r=c.close()
        self.assertEqual(len(self.b.calls),1)
        self.assertEqual(r["dropped"],1)
        self.assertEqual(r["pairs"][0]["agreement"],"match")
        self.assertEqual(self.a.calls[0]["messages"],self.b.calls[0]["messages"])
        self.assertNotIn("a@example.com",str(self.a.calls+self.b.calls))
        self.assertNotIn("tools",self.b.calls[0])
        self.assertNotIn("OK",json.dumps(r))

    def test_primary_does_not_wait_and_queue_is_bounded(self):
        c=self.make("slow",sample=100,capacity=1,limit=5)
        try:
            done=threading.Event()
            def request():
                c.chat("a")
                done.set()
            t=threading.Thread(target=request)
            t.start()
            self.assertTrue(self.b.started.wait(1))
            self.assertTrue(done.wait(1))
            c.chat("b")
            c.chat("c")
            self.assertEqual(c.dropped,1)
        finally:
            self.b.gate.set()
            t.join()

    def test_failures_and_attribution(self):
        for mode in ("offline","error","pending","fallback","different"):
            with self.subTest(mode=mode):
                c=self.make(mode,sample=100)
                r=c.chat("hello")
                self.assertEqual(r.json()["choices"][0]["message"]["content"],"OK")
                self.assertEqual(c.close()["pairs"][0]["agreement"],
                                 "different" if mode=="different" else "excluded")

    def test_no_mirror_on_failed_primary(self):
        c=self.make(sample=100)
        self.a.mode="error"
        self.assertEqual(c.chat("hello").status_code,503)
        self.assertFalse(c.close()["pairs"])

    def test_invalid_settings(self):
        for kwargs in [dict(sample=101),dict(limit=-1),dict(capacity=0)]:
            with self.assertRaises(ValueError):
                self.make(**kwargs)
        with self.assertRaises(ValueError):
            ShadowClient(None,None,"same","same")
