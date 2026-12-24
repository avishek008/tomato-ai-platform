import unittest
from unittest.mock import AsyncMock

from backend.gateway.schemas import ChatCompletionRequest, ChatCompletionResponse
from backend.gateway.guardrails.repair import prepare, validate_or_repair
from backend.gateway.guardrails.structured_output import InvalidOutput


def completion(content, reason="stop"):
    return ChatCompletionResponse(
        id="test", created=1, model="mock-model",
        choices=[{"message":{"role":"assistant","content":content},"finish_reason":reason}],
        usage={"prompt_tokens":3,"completion_tokens":2,"total_tokens":5},
    )


class TestRepair(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.raw = ChatCompletionRequest(model="auto", messages=[{"role":"user","content":"order"}],
                                         response_format={"type":"json_object"})
        self.request, self.schema = prepare(self.raw)

    async def test_valid_skips_repair(self):
        retry = AsyncMock()
        first = completion("{}")
        self.assertIs(await validate_or_repair(self.request,self.schema,first,retry), first)
        retry.assert_not_awaited()

    async def test_repair_is_metered_and_private(self):
        second = completion("{}")
        retry = AsyncMock(return_value=second)
        out = await validate_or_repair(self.request,self.schema,completion("invalid-private"),retry)
        retry.assert_awaited_once()
        corrected = retry.await_args.args[0]
        self.assertNotIn("invalid-private", corrected.model_dump_json())
        self.assertEqual(len(self.raw.messages), 1)
        self.assertEqual(len(corrected.messages), 3)
        self.assertEqual(out.usage.total_tokens, 10)
        self.assertEqual(second.usage.total_tokens, 5)

    async def test_invalid_twice(self):
        retry = AsyncMock(return_value=completion("invalid"))
        with self.assertRaises(InvalidOutput):
            await validate_or_repair(self.request,self.schema,completion("bad"),retry)
        retry.assert_awaited_once()

    async def test_no_filter_bypass_or_truncation_retry(self):
        retry = AsyncMock()
        for reason in ("length","content_filter"):
            with self.assertRaises(InvalidOutput):
                await validate_or_repair(self.request,self.schema,completion("{}",reason),retry)
        retry.assert_not_awaited()

    async def test_budget_failure_propagates(self):
        retry = AsyncMock(side_effect=RuntimeError("settlement failed"))
        with self.assertRaises(RuntimeError):
            await validate_or_repair(self.request,self.schema,completion("bad"),retry)
        retry.assert_awaited_once()
