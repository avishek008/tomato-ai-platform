"""Request-scoped pattern redaction. This module never logs message data."""
import json
import re
from collections import Counter
from typing import TYPE_CHECKING

from .exceptions import RedactionError
from .schemas import RedactionResult

if TYPE_CHECKING:
    from backend.gateway.schemas import ChatCompletionRequest

# Match an email before matching numbers inside it. Bound the local part.
# A twelve-digit 91 + mobile can also look like Aadhaar. Both are masked.
_PATTERN = re.compile(
    r"(?P<EMAIL>(?<![\w.%+\-])[\w.%+\-]{1,64}@"
    r"(?:[a-zA-Z0-9\-]{1,63}\.)+[a-zA-Z]{2,63}(?![\w-]))"
    r"|(?P<PAN>(?<![a-zA-Z0-9०-९])[a-zA-Z]{5}[0-9०-९]{4}[a-zA-Z](?![a-zA-Z0-9०-९]))"
    r"|(?P<GROUPED>(?<![0-9०-९])[2-9२-९][0-9०-९]{3}[ \-\u00a0][0-9०-९]{4}[ \-\u00a0][0-9०-९]{4}(?![0-9०-९]))"
    r"|(?P<PHONE>(?<![0-9०-९])(?:(?:\+?[9९][1१]|[0०])[ .\-\u00a0]?)?"
    r"[6-9६-९](?:[ .\-\u00a0]?[0-9०-९]){9}(?![0-9०-९]))"
    r"|(?P<AADHAAR>(?<![0-9०-९])[2-9२-९][0-9०-९]{3}[ \-\u00a0]?[0-9०-९]{4}"
    r"[ \-\u00a0]?[0-9०-९]{4}(?![0-9०-९]))"
)
# Applied only to validated JSON. Leave unrelated numeric literals intact.
_TOKEN = re.compile(r'"(?:[^"\\]++|\\.)*+"|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')


def _mask(text: str, counts: Counter) -> str:
    def replace(match):
        kind = "AADHAAR" if match.lastgroup == "GROUPED" else match.lastgroup
        counts[kind] += 1
        return f"[REDACTED_{kind}]"
    return _PATTERN.sub(replace, text)


def redact_text(text: str) -> str:
    return _mask(text, Counter())


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RedactionError()
        result[key] = value
    return result


def _invalid(_):
    raise RedactionError()


def _content(text: str, counts: Counter, *, arguments=False, tool_result=False) -> str:
    start = text.lstrip()[:1]
    if not arguments and _PATTERN.fullmatch(text.strip()) and text.strip().isdigit():
        masked = _mask(text, counts)
        return json.dumps(masked) if tool_result else masked
    if not arguments and start not in ('{', '[', '"'):
        return _mask(text, counts)

    try:
        parsed = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
    except json.JSONDecodeError:
        # Free-form messages and tool results can start with punctuation.
        # Fail closed if a malformed document could conceal escaped values.
        if arguments or '\\' in text:
            raise RedactionError() from None
        return _mask(text, counts)
    if arguments and not isinstance(parsed, dict):
        raise RedactionError()

    def replace(match):
        raw = match[0]
        if raw.startswith('"'):
            value = json.loads(raw)
            if re.compile(r'\s*:').match(text, match.end()):
                if _PATTERN.search(value):
                    raise RedactionError()
                return raw
            cleaned = _mask(value, counts)
            return raw if cleaned == value else json.dumps(cleaned)
        if _PATTERN.fullmatch(raw):
            return json.dumps(_mask(raw, counts))
        return raw

    return _TOKEN.sub(replace, text)


def _check_schema(value, depth=0):
    # Rewriting schema keys, enum values or constraints can change tool semantics.
    if depth > 64:
        raise RedactionError()
    if isinstance(value, dict):
        for key, child in value.items():
            _check_schema(key, depth+1)
            _check_schema(child, depth+1)
    elif isinstance(value, list):
        for child in value:
            _check_schema(child, depth+1)
    elif isinstance(value, (str, int)) and _PATTERN.search(str(value)):
        raise RedactionError()


def redact_request(request: "ChatCompletionRequest") -> RedactionResult:
    """Sanitize a private copy, preserving tool IDs, names and opaque metadata."""
    counts = Counter()
    try:
        if getattr(request, "response_format", None):
            _check_schema(request.response_format)
        clean = request.model_copy(deep=True)
        for message in clean.messages:
            if message.content is not None:
                message.content = _content(message.content, counts, tool_result=message.role == "tool")
            for call in message.tool_calls or ():
                fn = call.function
                fn.arguments = _content(fn.arguments, counts, arguments=True)
                if len(fn.arguments) > 65536:
                    raise RedactionError()
                fn.parsed_arguments()
        for tool in clean.tools or ():
            fn = tool.function
            if fn.description is not None:
                fn.description = _mask(fn.description, counts)
                if len(fn.description) > 4096:
                    raise RedactionError()
            _check_schema(fn.parameters)
        return RedactionResult(clean, dict(counts))
    except (ValueError, RecursionError, OverflowError):
        raise RedactionError() from None
