import json
import unittest

from backend.gateway.guardrails.exceptions import RedactionError
from backend.gateway.guardrails.redactor import redact_request, redact_text
from backend.gateway.schemas import ChatCompletionRequest


def history(arguments='{"email":"a@example.org"}', result='{"mobile":9876543210}'):
    return ChatCompletionRequest(model="auto", messages=[
        {"role": "system", "content": "Support a@example.org"},
        {"role": "user", "content": "Call 9876543210"},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_001", "type": "function",
            "extra_content": {"google": {"thought_signature": "opaque"}},
            "function": {"name": "lookup", "arguments": arguments},
        }]},
        {"role": "tool", "tool_call_id": "call_001", "content": result},
    ], tools=[{"type":"function", "function":{
        "name":"lookup", "description":"Support a@example.org",
        "parameters":{"type":"object", "properties":{}},
    }}])


class TestRedactor(unittest.TestCase):
    def test_patterns(self):
        for kind, examples in {
            "EMAIL": ["a@example.org", "demo+tag@shop.example.in"],
            "PAN": ["ABCDE1234F", "abcde1234f"],
            "PHONE": ["9876543210", "+91 98765 43210", "09876543210", "91-98765-43210"],
            "AADHAAR": ["234567891234", "6789 0123 4567", "2345-6789-1234"],
        }.items():
            for example in examples:
                with self.subTest(example=example):
                    self.assertEqual(redact_text(example), f"[REDACTED_{kind}]")

    def test_unicode_and_punctuation(self):
        self.assertEqual(redact_text("ईमेल a@x.in, ₹1299."), "ईमेल [REDACTED_EMAIL], ₹1299.")

    def test_unrelated(self):
        text = "ORD-1001 123456789012345 2026-12-24 ₹1,299 [REDACTED_PHONE]"
        self.assertEqual(redact_text(text), text)

    def test_copy_and_counts(self):
        original = history()
        before = original.model_dump_json()
        result = redact_request(original)
        self.assertEqual(before, original.model_dump_json())
        self.assertEqual(result.counts, {"EMAIL": 3, "PHONE": 2})
        self.assertEqual(result.total, 5)
        self.assertNotIn("example.org", result.request.model_dump_json())
        self.assertNotIn("9876543210", result.request.model_dump_json())
        self.assertNotIn("messages", repr(result))

    def test_tool_history(self):
        clean = redact_request(history()).request
        call = clean.messages[2].tool_calls[0]
        self.assertEqual(call.id, clean.messages[3].tool_call_id)
        self.assertEqual(call.extra_content["google"]["thought_signature"], "opaque")
        self.assertEqual(call.function.parsed_arguments()["email"], "[REDACTED_EMAIL]")
        self.assertEqual(json.loads(clean.messages[3].content)["mobile"], "[REDACTED_PHONE]")
        ChatCompletionRequest.model_validate_json(clean.model_dump_json())

    def test_escaped_nested_strings(self):
        doc = r'{"a":[{"mail":"a\u0040example.org"}],"price":1.2300}'
        clean = redact_request(history(result=doc)).request.messages[3].content
        self.assertIn("1.2300", clean)
        self.assertEqual(json.loads(clean)["a"][0]["mail"], "[REDACTED_EMAIL]")

    def test_idempotent(self):
        request = history()
        request.messages[0].content = "a@example.org"
        clean = redact_request(request).request
        again = redact_request(clean)
        self.assertEqual(again.total, 0)
        self.assertEqual(again.request, clean)

    def test_streaming(self):
        request = history()
        request.stream = True
        clean = redact_request(request).request
        self.assertTrue(clean.stream)
        self.assertNotIn("9876543210", clean.model_dump_json())

    def test_reject_unsafe_json(self):
        for doc in ['{"x":1,"x":2}', '{"a@example.org":1}', '{"x":NaN}']:
            with self.assertRaises(RedactionError) as error:
                redact_request(history(result=doc))
            self.assertNotIn("example.org", str(error.exception))

    def test_reject_invalid_arguments(self):
        with self.assertRaises(RedactionError):
            redact_request(history(arguments='{"x":'))

    def test_schema_safety(self):
        request = history()
        request.tools[0].function.parameters["examples"] = ["a@example.org"]
        with self.assertRaises(RedactionError):
            redact_request(request)

    def test_tool_scalar(self):
        clean = redact_request(history(result="9876543210")).request
        self.assertEqual(json.loads(clean.messages[-1].content), "[REDACTED_PHONE]")

    def test_ordinary_brackets(self):
        request = history()
        request.messages[1].content = "[urgent] call 9876543210"
        self.assertEqual(redact_request(request).request.messages[1].content,
                         "[urgent] call [REDACTED_PHONE]")
