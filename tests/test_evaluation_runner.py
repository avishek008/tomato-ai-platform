import asyncio
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from backend.evaluations.runner import Case, Plan, Reply, Revision, run, summarize


class TestEvaluation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.team, self.prompt = uuid4(), uuid4()
        self.revs = [Revision(self.team, self.prompt, v, f"V{v}", "{{question}}") for v in (1, 2)]
        self.data = dict(versions=[1, 2], models=["model-a", "model-b"],
                         cases=[Case(key="a", values={"question": "private input"}, expected="YES"),
                                Case(key="b", values={"question": "other"}, expected="NO")])
        self.plan = Plan(**self.data)

    async def execute_plan(self, invoke, **kw):
        return await run(self.plan, team_id=self.team, prompt_id=self.prompt,
                         revisions=self.revs, invoke=invoke, **kw)

    def test_duplicates(self):
        for key in ("versions", "models", "cases"):
            with self.assertRaises(ValueError):
                Plan(**{**self.data, key: [self.data[key][0]] * 2})

    def test_bound(self):
        cases = [Case(key=str(i), values={}, expected="ok") for i in range(26)]
        with self.assertRaises(ValueError):
            Plan(**{**self.data, "cases": cases})

    def test_model_selection(self):
        for model in ("auto", "openrouter/free", " "):
            with self.assertRaises(ValueError):
                Plan(**{**self.data, "models": [model]})

    async def test_matrix(self):
        async def answer(call):
            self.assertEqual(call.messages[0]["content"], f"V{call.version}")
            self.assertEqual(call.temperature, 0)
            return Reply(call.model, " YES " if call.case_key == "a" else "NO", uuid4())
        rows = await self.execute_plan(answer)
        self.assertEqual(len(rows), 8)
        self.assertEqual(len(summarize(rows)), 4)
        self.assertTrue(all(row.outcome == "pass" for row in rows))
        self.assertNotIn("private input", repr(rows))

    async def test_scope(self):
        invoke = AsyncMock()
        for team, prompt in ((uuid4(), self.prompt), (self.team, uuid4())):
            self.revs[1] = Revision(team, prompt, 2, "", "{{question}}")
            with self.assertRaises(ValueError):
                await self.execute_plan(invoke)
        invoke.assert_not_awaited()

    async def test_missing_revision(self):
        self.revs.pop()
        with self.assertRaises(ValueError):
            await self.execute_plan(AsyncMock())

    async def test_preflight(self):
        self.revs[1] = Revision(self.team, self.prompt, 2, "", "{{missing}}")
        invoke = AsyncMock()
        with self.assertRaises(ValueError):
            await self.execute_plan(invoke)
        invoke.assert_not_awaited()

    async def test_wrong_model(self):
        rows = await self.execute_plan(AsyncMock(return_value=Reply("other", "YES", uuid4())))
        self.assertTrue(all(row.outcome == "wrong_model" for row in rows))

    async def test_invalid_success(self):
        for args, outcome in ((dict(fallback=True), "wrong_model"), (dict(cache_hit=True), "cached"),
                              (dict(finish_reason="length"), "incomplete")):
            async def answer(call):
                return Reply(call.model, "YES", uuid4(), **args)
            rows = await self.execute_plan(answer)
            self.assertTrue(all(row.outcome == outcome for row in rows))

    async def test_denominator(self):
        async def answer(call):
            if call.case_key == "a":
                raise RuntimeError("secret payload")
            return Reply(call.model, "NO", uuid4())
        rows = await self.execute_plan(answer)
        self.assertNotIn("secret payload", repr(rows))
        for group in summarize(rows):
            self.assertEqual((group["accuracy"], group["errors"]), (0.5, 1))

    async def test_mismatch(self):
        async def answer(call):
            return Reply(call.model, "yes", uuid4())
        self.assertTrue(all(g["mismatches"] == 2 for g in summarize(await self.execute_plan(answer))))

    async def test_timeout(self):
        async def slow(call):
            await asyncio.sleep(1)
        rows = await self.execute_plan(slow, timeout=0.002)
        self.assertTrue(all(r.outcome == "timeout" for r in rows))

    async def test_cancel(self):
        invoke = AsyncMock(side_effect=asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await self.execute_plan(invoke)
        invoke.assert_awaited_once()
