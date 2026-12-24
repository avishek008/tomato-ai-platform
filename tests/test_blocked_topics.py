import json
from types import SimpleNamespace as NS
import unittest

from backend.gateway.guardrails.topics import BlockedTopicError, enforce_topics


def chat(text, role="user"):
    return NS(messages=[NS(content=text, role=role, tool_calls=None)], tools=None)


class TestTopics(unittest.TestCase):
    def blocked(self, text, term="gambling"):
        with self.assertRaises(BlockedTopicError):
            enforce_topics(chat(text), (term,))

    def test_case(self):
        self.blocked("Discuss GAMBLING!")

    def test_width(self):
        self.blocked("Ｇａｍｂｌｉｎｇ")

    def test_format_char(self):
        self.blocked("gam\u200bbling")

    def test_phrase(self):
        self.blocked("online\n   gambling", "online gambling")

    def test_dash(self):
        self.blocked("online—gambling", "online gambling")

    def test_boundary(self):
        enforce_topics(chat("party, cartoon, artist"), ["art"])

    def test_later_match(self):
        self.blocked("cartoon art!", "art")

    def test_hindi(self):
        self.blocked("यह जुआ है।", "जुआ")
        enforce_topics(chat("राजनीति"), ["राज"])

    def test_literal(self):
        enforce_topics(chat("any text"), [".*"])
        self.blocked("literal .* here", ".*")

    def test_blank(self):
        enforce_topics(chat("hello"), ["  ", "\u200b"])

    def test_tenant_isolation(self):
        request = chat("gambling")
        with self.assertRaises(BlockedTopicError) as error:
            enforce_topics(request, ["gambling"])
        self.assertEqual(str(error.exception), "")
        enforce_topics(request, ["politics"])
        self.assertEqual(request.messages[0].content, "gambling")

    def test_tool_result(self):
        with self.assertRaises(BlockedTopicError):
            enforce_topics(chat(r'{"x":["gamb\u006cing"]}', "tool"), ["gambling"])

    def test_arguments(self):
        request = chat(None, "assistant")
        fn = NS(name="lookup", parsed_arguments=lambda: json.loads('{"q":"gambling"}'))
        request.messages[0].tool_calls = [NS(function=fn)]
        with self.assertRaises(BlockedTopicError):
            enforce_topics(request, ["gambling"])

    def test_schema_description(self):
        request = chat("hello")
        fn = NS(name="lookup", description=None, parameters={"description":"gambling"})
        request.tools = [NS(function=fn)]
        with self.assertRaises(BlockedTopicError):
            enforce_topics(request, ["gambling"])

    def test_prose(self):
        enforce_topics(chat("[urgent] hello"), ["gambling"])
