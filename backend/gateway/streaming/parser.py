import json

from collections.abc import (
    AsyncIterable,
    AsyncIterator,
)

from typing import Any


MAX_EVENT_BYTES = 1_048_576


class StreamProtocolError(Exception):
    """The upstream stream contains invalid data."""


class StreamProviderError(Exception):
    """The provider returned an in-stream error."""


async def parse_sse_events(
    lines: AsyncIterable[str],
    *,
    max_event_bytes: int = MAX_EVENT_BYTES,
) -> AsyncIterator[str]:

    if (
        type(max_event_bytes) is not int
        or max_event_bytes <= 0
    ):

        raise ValueError(
            "Maximum event size must be positive"
        )

    data_lines: list[str] = []

    event_size = 0

    first_line = True

    async for line in lines:

        if first_line:

            line = line.removeprefix("\ufeff")

            first_line = False

        line = line.rstrip("\r\n")

        # Empty line terminates the current SSE event.
        if line == "":

            if data_lines:

                yield "\n".join(data_lines)

            data_lines = []

            event_size = 0

            continue

        event_size += (
            len(line.encode("utf-8")) + 1
        )

        if event_size > max_event_bytes:

            raise StreamProtocolError(
                "Provider SSE event exceeds size limit"
            )

        # Ignore heartbeat comments.
        if line.startswith(":"):
            continue

        field, separator, value = line.partition(":")

        if field != "data":
            continue

        if not separator:

            value = ""

        elif value.startswith(" "):

            value = value[1:]

        data_lines.append(value)

    # Reject incomplete events rather than accepting
    # potentially truncated provider output.
    if data_lines:

        raise StreamProtocolError(
            "Incomplete SSE event"
        )


async def parse_provider_stream(
    lines: AsyncIterable[str],
    *,
    max_event_bytes: int = MAX_EVENT_BYTES,
) -> AsyncIterator[dict[str, Any]]:

    async for event in parse_sse_events(
        lines,
        max_event_bytes=max_event_bytes,
    ):

        if event.strip() == "[DONE]":
            return

        if not event.strip():
            continue

        try:

            payload = json.loads(event)

        except (ValueError, RecursionError):

            raise StreamProtocolError(
                "Invalid provider streaming JSON"
            ) from None

        if not isinstance(payload, dict):

            raise StreamProtocolError(
                "Provider streaming payload must be an object"
            )

        if "error" in payload:

            raise StreamProviderError(
                "Upstream provider reported a streaming error"
            )

        yield payload

    raise StreamProtocolError(
        "Provider stream ended without [DONE]"
    )