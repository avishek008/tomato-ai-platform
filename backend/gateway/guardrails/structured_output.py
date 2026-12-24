"""Bounded JSON object contracts. No reference resolution or client regexes."""
import json
import math
import re
from decimal import Decimal
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError


class InvalidContract(ValueError):
    pass


class InvalidOutput(ValueError):
    pass


def require(ok):
    if not ok:
        raise InvalidContract("Invalid or unsupported response format")


def _tree(root, *, max_depth, max_nodes):
    stack = [(root, 0)]
    while stack:
        value, depth = stack.pop()
        max_nodes -= 1
        if depth > max_depth or max_nodes < 0:
            raise ValueError()
        if isinstance(value, dict):
            stack.extend((v, depth + 1) for v in value.values())
            for key in value:
                key.encode("utf-8")
        elif isinstance(value, list):
            stack.extend((v, depth + 1) for v in value)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError()
        elif isinstance(value, str):
            value.encode("utf-8")


def _check(node):
    require(isinstance(node, dict))
    require(set(node) <= {
        "type", "properties", "required", "additionalProperties", "items",
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
        "minLength", "maxLength", "minItems", "maxItems", "minProperties",
        "maxProperties", "enum", "const", "description", "title",
    })
    if "additionalProperties" in node:
        require(type(node["additionalProperties"]) is bool)
    if "properties" in node:
        require(isinstance(node["properties"], dict))
        for sub in node["properties"].values():
            _check(sub)
    if "items" in node:
        _check(node["items"])
    if "enum" in node:
        require(isinstance(node["enum"], list) and 0 < len(node["enum"]) <= 64)


def contract(fmt: dict[str, Any] | None):
    if fmt is None or fmt == {"type": "text"}:
        return None
    if fmt == {"type": "json_object"}:
        return {"type": "object"}
    try:
        require(set(fmt) == {"type", "json_schema"} and fmt["type"] == "json_schema")
        spec = fmt["json_schema"]
        require(isinstance(spec, dict) and set(spec) <= {"name", "schema", "strict", "description"})
        require(isinstance(spec.get("name"), str) and
                re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", spec["name"]))
        require(type(spec.get("strict", True)) is bool)
        require(isinstance(spec.get("description", ""), str))
        schema = spec.get("schema")
        require(isinstance(schema, dict) and schema.get("type") == "object")
        _tree(fmt, max_depth=18, max_nodes=512)
        require(len(json.dumps(fmt, allow_nan=False).encode()) <= 16384)
        _check(schema)
        Draft202012Validator.check_schema(schema)
        return schema
    except (SchemaError, ValueError, TypeError, RecursionError, OverflowError):
        raise InvalidContract("Invalid or unsupported response format") from None


def _reject(_):
    raise ValueError()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError()
    return obj


def _finite_float(value):
    number = Decimal(value)
    if not number.is_finite() or abs(number.adjusted()) > 308:
        raise ValueError()
    return int(number) if number == number.to_integral_value() else number


def validate_output(text, schema):
    """Call with a schema already checked by contract(). Never echo a rejected value."""
    try:
        if not isinstance(text, str) or len(text.encode("utf-8")) > 131072:
            raise ValueError()
        obj = json.loads(text, object_pairs_hook=_unique, parse_constant=_reject,
                         parse_float=_finite_float)
        _tree(obj, max_depth=32, max_nodes=8192)
        numeric_schema = json.loads(json.dumps(schema), parse_float=_finite_float)
        if not isinstance(obj, dict) or not Draft202012Validator(numeric_schema).is_valid(obj):
            raise ValueError()
    except (ValueError, TypeError, ArithmeticError, RecursionError):
        raise InvalidOutput("Invalid structured response") from None
    return obj
