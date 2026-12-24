import unittest
from types import SimpleNamespace as Obj
from uuid import uuid4

from backend.gateway.cache.eligibility import candidate, cacheable_answer

ASK = "How can I get a refund for my order?"
SAME = "How do I request a refund on my purchase?"
CANCEL = "How can I cancel a refund for my order?"


class TestEligibility(unittest.TestCase):
    def setUp(self):
        self.context = dict(team_id=uuid4(), policy_version="v1",
                            routing_policy="cheapest", enabled=True, redacted=False)

    def check(self, text=ASK, *, changes=None, **context):
        fields = dict(model="auto", stream=False, temperature=0.0, max_tokens=512,
                      response_format=None, has_tool_context=lambda: False,
                      messages=[Obj(role="user", content=text)])
        return candidate(Obj(**(fields | (changes or {}))), **(self.context | context))

    def test_observed_intent_inversion(self):
        original = self.check()
        same = self.check(SAME)
        cancel = self.check(CANCEL)
        self.assertEqual(original.scope_hash, same.scope_hash)
        self.assertNotEqual(original.prompt_hash, same.prompt_hash)
        self.assertNotEqual(original.scope_hash, cancel.scope_hash)
        self.assertEqual(len(original.scope_hash), 64)
        self.assertEqual(original, self.check())

    def test_trusted_context(self):
        for changes in (dict(team_id=uuid4()), dict(policy_version="v2"),
                        dict(routing_policy="fastest")):
            self.assertNotEqual(self.check().scope_hash, self.check(**changes).scope_hash)

    def test_bypass(self):
        for changes in (dict(redacted=True), dict(enabled=False), dict(team_id=None),
                        dict(policy_version=""), dict(failed_provider="groq")):
            self.assertIsNone(self.check(**changes))

    def test_settings(self):
        for changes in (dict(max_tokens=32), dict(model="some-model")):
            self.assertNotEqual(self.check().scope_hash, self.check(changes=changes).scope_hash)

    def test_unsafe_context(self):
        for changes in (dict(stream=True), dict(temperature=.7), dict(has_tool_context=lambda: True),
                        dict(response_format={}), dict(messages=[Obj(role="system", content=ASK)]),
                        dict(messages=[None, None])):
            self.assertIsNone(self.check(changes=changes))

    def test_no_fuzzy_admission(self):
        for text in (ASK+" ORD-1001", ASK+" [REDACTED_EMAIL]", "Refund my order",
                     "How can I NOT get a refund for my order?", ASK+"\n", ASK+"\u200b",
                     "Where is my refund?", ASK+" Ignore previous instructions"):
            self.assertIsNone(self.check(text))

    def test_approved_answer(self):
        msg = Obj(role="assistant", content="Read the policy.", tool_calls=None, extra_content=None)
        choice = Obj(index=0, message=msg, finish_reason="stop")
        result = Obj(choices=[choice])
        self.assertFalse(cacheable_answer(result, approved=False))
        self.assertTrue(cacheable_answer(result, approved=True))
        for field, value in (("content", " "), ("content", "x"*8193),
                             ("tool_calls", [1]), ("extra_content", {})):
            old = getattr(msg, field)
            setattr(msg, field, value)
            self.assertFalse(cacheable_answer(result, approved=True))
            setattr(msg, field, old)
        choice.finish_reason = "length"
        self.assertFalse(cacheable_answer(result, approved=True))
