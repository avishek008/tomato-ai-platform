"""Literal tenant topic checks on inbound conversation and tool data."""
import json
import unicodedata as ud
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.gateway.schemas import ChatCompletionRequest


class BlockedTopicError(Exception):
    """Do not include request text or a policy term in this exception."""


def normalize(text: str) -> str:
    text = ud.normalize("NFKC", text).casefold()
    chars = []
    for c in text:
        category = ud.category(c)
        if category == "Cf":
            continue
        chars.append(" " if c == "_" or category == "Pd" else c)
    return " ".join("".join(chars).split())


def _word(c: str) -> bool:
    return c.isalnum() or ud.category(c).startswith("M")


def _contains(text: str, phrase: str) -> bool:
    start = text.find(phrase)
    while start >= 0:
        end = start + len(phrase)
        if (start == 0 or not _word(text[start-1])) and (
            end == len(text) or not _word(text[end])
        ):
            return True
        start = text.find(phrase, start + 1)
    return False


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)


def _fields(request: "ChatCompletionRequest") -> Iterator[str]:
    for message in request.messages:
        if message.content:
            text = message.content
            yield text
            if text.lstrip().startswith(("{", "[", '"')):
                try:
                    obj = json.loads(text)
                except json.JSONDecodeError:
                    # Ordinary prose may also start with punctuation.
                    pass
                else:
                    yield from _strings(obj)
        for call in message.tool_calls or ():
            yield call.function.name
            yield from _strings(call.function.parsed_arguments())
    if getattr(request, "response_format", None):
        yield from _strings(request.response_format)
    for tool in request.tools or ():
        yield tool.function.name
        if tool.function.description:
            yield tool.function.description
        yield from _strings(tool.function.parameters)


def enforce_topics(request: "ChatCompletionRequest", blocked_topics: Iterable[str]) -> None:
    """Run before redaction. The router handles malformed JSON via RedactionError."""
    phrases = {term for item in blocked_topics if (term := normalize(item))}
    if not phrases:
        return
    try:
        for field in _fields(request):
            text = normalize(field)
            if any(_contains(text, phrase) for phrase in phrases):
                raise BlockedTopicError()
    except (ValueError, RecursionError, OverflowError):
        from .exceptions import RedactionError
        raise RedactionError() from None
