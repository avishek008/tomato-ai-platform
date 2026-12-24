import unittest
from backend.gateway.guardrails.structured_output import (
    contract, InvalidContract, InvalidOutput, validate_output,
)


def format_for(schema):
    return {"type": "json_schema", "json_schema": {"name":"refund", "schema":schema}}


class TestContracts(unittest.TestCase):
    def test_text(self):
        self.assertIsNone(contract(None))
        self.assertIsNone(contract({"type":"text"}))

    def test_object(self):
        self.assertEqual(contract({"type":"json_object"}), {"type":"object"})

    def test_nested(self):
        schema = contract(format_for({"type":"object", "required":["items"],
            "properties":{"items":{"type":"array","items":{"type":"integer"}}}}))
        self.assertEqual(validate_output('{"items":[1]}',schema), {"items":[1]})
        with self.assertRaises(InvalidOutput):
            validate_output('{"items":[true]}', schema)

    def test_invalid_output(self):
        for value in ['[]','null','{"x":1,"x":2}','{"x":1e999}', '{"x":NaN}',
                      'markdown {}', None, '{} extra', '{"x":"'+('a'*131072)+'"}']:
            with self.subTest(value_type=type(value).__name__), self.assertRaises(InvalidOutput):
                validate_output(value, {"type":"object"})

    def test_invalid_contract(self):
        for schema in [{"type":"string"}, {"type":"object","required":"a"},
                       {"type":"object","properties":{"x":{"$ref":"https://example.org"}}},
                       {"type":"object","properties":{"x":{"pattern":"x"}}},
                       {"type":"object","description":"x"*17000},
                       {"type":"object","items":{"type":"invalid"}}]:
            with self.subTest(keys=list(schema)), self.assertRaises(InvalidContract):
                contract(format_for(schema))

    def test_strict_object(self):
        schema = contract(format_for({"type":"object", "additionalProperties":False,
            "properties":{"status":{"enum":["approved","rejected"]}}, "required":["status"]}))
        for text in ['{}','{"status":"other"}','{"status":"approved","extra":2}']:
            with self.assertRaises(InvalidOutput):
                validate_output(text,schema)
