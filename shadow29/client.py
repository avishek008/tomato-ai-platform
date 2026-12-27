"""Opt-in text-only mirroring. One instance per authorized primary/candidate pair."""
import hashlib
import queue
import secrets
import threading
import time
import uuid
from decimal import Decimal

from backend.gateway.guardrails.redactor import redact_text

TARGETS = (("groq", "openai/gpt-oss-20b"), ("openrouter", "liquid/lfm-3-1.7b:free"))
CHAT = "/v1/chat/completions"


def _answer(response):
    choice = response.json()["choices"][0]
    text = choice["message"]["content"]
    if choice["finish_reason"] != "stop" or not isinstance(text, str) or not text.strip():
        raise ValueError("Incomplete answer")
    return hashlib.sha256(text.strip().encode()).digest()


def _call(client, key, role, text):
    start = time.monotonic()
    response = client.post(CHAT, headers={"Authorization": "Bearer " + key}, json={
        "model": TARGETS[role][1], "temperature": 0, "max_tokens": 512,
        "stream": False, "messages": [{"role": "user", "content": text}]})
    return response, round((time.monotonic() - start) * 1000)


def _measure(client, key, role, response, ms):
    result = dict(http=response.status_code, ms=ms, verified=False)
    try:
        rid = str(uuid.UUID(response.headers["X-Tomato-Request-ID"]))
        for delay in (0, 1, 2, 4):
            if delay:
                time.sleep(delay)
            trace = client.get("/v1/traces/" + rid, headers={"Authorization": "Bearer " + key})
            if trace.status_code != 404:
                break
        if trace.status_code != 200:
            return result
        t = trace.json()
        if t["request_id"] != rid:
            return result
        result["provider"] = t["provider"] if t["provider"] in ("groq", "openrouter") else "unknown"
        if t["accounting"] == "complete":
            amount = Decimal(t["settled_inr"])
            if amount.is_finite() and amount >= 0:
                result.update(inr=format(amount, "f"), tokens=int(t["settled_tokens"]))
        provider, model = TARGETS[role]
        result["verified"] = (response.status_code == 200 and t["outcome"] == "success"
            and "inr" in result and t["provider"] == provider and not t["fallback"]
            and t["cache"] != "HIT" and response.headers.get("X-Tomato-Provider") == provider
            and any(a["status"] == "settled" and a["provider"] == provider
                    and a["model"] == model for a in t["route"]))
    except Exception:
        pass
    return result


class ShadowClient:
    """Use separate, bounded HTTPS clients with timeouts. Close after producers stop."""
    def __init__(self, primary, candidate, primary_key, candidate_key, *,
                 sample=0, limit=2, capacity=4):
        if not primary_key or not candidate_key or primary_key == candidate_key:
            raise ValueError("Use two different team credentials")
        if not all(type(v) is int for v in (sample, limit, capacity)) or not (
                0 <= sample <= 100 and 0 <= limit <= 100 and 1 <= capacity <= 32):
            raise ValueError("Invalid sampling or capacity")
        self.clients = primary, candidate
        self.keys = primary_key, candidate_key
        self.sample, self.left = sample, limit
        self.jobs = queue.Queue(capacity)
        self.lock = threading.Lock()
        self.rows = []
        self.dropped = 0
        self.closed = False
        self.worker = threading.Thread(target=self._consume, daemon=True)
        self.worker.start()

    def chat(self, text):
        if not isinstance(text, str) or not 0 < len(text) <= 4000:
            raise ValueError("Expected plain text of 1 to 4000 characters")
        safe = redact_text(text)
        response, ms = _call(self.clients[0], self.keys[0], 0, safe)
        if response.status_code == 200 and self.sample:
            try:
                if secrets.randbelow(100) < self.sample:
                    digest = _answer(response)
                    with self.lock:
                        if self.closed or not self.left:
                            self.dropped += 1
                        else:
                            self.jobs.put_nowait((safe, response, ms, digest))
                            self.left -= 1
            except Exception:
                with self.lock:
                    self.dropped += 1
        return response

    def _consume(self):
        while True:
            job = self.jobs.get()
            try:
                if job is None:
                    return
                self._compare(*job)
            except Exception:
                self.rows.append({"agreement": "worker error"})
            finally:
                del job
                self.jobs.task_done()

    def _compare(self, safe, response, ms, digest):
        row = {"agreement": "excluded"}
        try:
            candidate, duration = _call(self.clients[1], self.keys[1], 1, safe)
            row["candidate"] = _measure(self.clients[1], self.keys[1], 1, candidate, duration)
            other = _answer(candidate)
        except Exception:
            other = None
        row["primary"] = _measure(self.clients[0], self.keys[0], 0, response, ms)
        if other and row["primary"]["verified"] and row["candidate"]["verified"]:
            row["agreement"] = "match" if digest == other else "different"
        self.rows.append(row)

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.jobs.put(None)
        self.worker.join()
        return {"pairs": self.rows, "dropped": self.dropped}
