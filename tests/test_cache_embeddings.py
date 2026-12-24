import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from backend.gateway.cache.embeddings import DIM, MiniLM, pool


class TestPool(unittest.TestCase):
    def test_mask_and_normalization(self):
        x = np.zeros((1, 3, DIM))
        x[0, 0, 0], x[0, 1, 1], x[0, 2, 2] = 3, 4, 100
        result = pool(x, np.array([[1, 1, 0]]))
        self.assertEqual(len(result), DIM)
        self.assertEqual(result[:3], [.6, .8, 0.])

    def test_invalid(self):
        for value in (0, np.nan, np.inf):
            with self.assertRaises(ValueError):
                pool(np.full((1, 1, DIM), value), np.ones((1, 1)))
        with self.assertRaises(ValueError):
            pool(np.ones((1, 1, DIM)), np.zeros((1, 1)))
        with self.assertRaises(ValueError):
            pool(np.ones((1, 1, 12)), np.ones((1, 1)))


class TestEncoder(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        m = self.model = MiniLM.__new__(MiniLM)
        m._job = None
        m.session = Mock()
        m.inputs = ["input_ids", "attention_mask", "token_type_ids"]
        m.tokenizer = Mock()
        m.tokenizer.token_to_id.return_value = 100
        m.tokenizer.encode.return_value = SimpleNamespace(
            ids=[101, 123, 102], attention_mask=[1]*3,
            type_ids=[0]*3, special_tokens_mask=[1, 0, 1])
        m.session.run.return_value = [np.ones((1, 3, DIM))]

    async def test_output(self):
        result = await self.model.embed("refund")
        self.assertEqual(len(result), DIM)
        self.assertAlmostEqual(np.linalg.norm(result), 1.)
        feed = self.model.session.run.call_args.args[1]
        self.assertEqual(feed["input_ids"].dtype, np.int64)
        self.assertEqual(feed["input_ids"].tolist(), [[101, 123, 102]])

    async def test_input_limits(self):
        for text in ("", "  ", "x"*4097):
            self.assertIsNone(await self.model.embed(text))
        self.model.tokenizer.encode.assert_not_called()

    async def test_unsupported(self):
        for ids in ([101, 100, 102], [1]*257):
            self.model.tokenizer.encode.return_value.ids = ids
            self.assertIsNone(await self.model.embed("example"))
        self.model.session.run.assert_not_called()

    async def test_busy_and_cancel(self):
        started, release = threading.Event(), threading.Event()

        def slow(text):
            started.set()
            release.wait(3)

        self.model._encode = slow
        task = asyncio.create_task(self.model.embed("first"))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            self.assertIsNone(await self.model.embed("second"))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIsNone(await self.model.embed("third"))
        finally:
            release.set()
            await self.model._job

    async def test_recovery(self):
        self.model.session.run.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            await self.model.embed("first")
        self.model.session.run.side_effect = None
        self.assertEqual(len(await self.model.embed("retry")), DIM)
