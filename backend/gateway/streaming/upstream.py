from collections.abc import (
    AsyncIterable,
    AsyncIterator,
)

from typing import Any

from pydantic import ValidationError

from backend.gateway.schemas import TokenUsage

from backend.gateway.streaming.parser import (
    MAX_EVENT_BYTES,
    StreamProtocolError,
    parse_provider_stream,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)


async def bounded_stream_lines(
    chunks: AsyncIterable[bytes],
    *,
    max_line_bytes: int = MAX_EVENT_BYTES,
) -> AsyncIterator[str]:

    if (
        type(max_line_bytes) is not int
        or max_line_bytes <= 0
    ):

        raise ValueError(
            "Maximum line size must be positive"
        )

    buffer = bytearray()

    async for chunk in chunks:

        start = 0

        while start < len(chunk):

            end = chunk.find(b"\n", start)

            if end == -1:

                remaining = len(chunk) - start

                if len(buffer) + remaining > max_line_bytes:

                    raise StreamProtocolError(
                        "Provider SSE line exceeds size limit"
                    )

                buffer.extend(chunk[start:])

                break

            if len(buffer) + end - start > max_line_bytes:

                raise StreamProtocolError(
                    "Provider SSE line exceeds size limit"
                )

            buffer.extend(chunk[start:end])

            try:

                line = buffer.decode("utf-8")

            except UnicodeDecodeError:

                raise StreamProtocolError(
                    "Invalid UTF-8 in provider stream"
                ) from None

            buffer.clear()

            yield line.removesuffix("\r")

            start = end + 1

    if buffer:

        try:

            yield buffer.decode("utf-8").removesuffix(
                "\r"
            )

        except UnicodeDecodeError:

            raise StreamProtocolError(
                "Invalid UTF-8 in provider stream"
            ) from None


def extract_usage(
    payload: dict[str, Any],
) -> TokenUsage | None:

    usage = payload.get("usage")

    # Compatibility with provider-specific
    # streaming usage metadata.
    if usage is None:

        extra = payload.get("x_groq")

        if isinstance(extra, dict):

            usage = extra.get("usage")

    if usage is None:

        return None

    try:

        return TokenUsage.model_validate(
            usage,
            strict=True,
        )

    except ValidationError:

        raise StreamProtocolError(
            "Invalid provider streaming usage"
        ) from None


async def normalize_provider_stream(
    lines: AsyncIterable[str],
) -> AsyncIterator[ChatCompletionChunk]:

    final_usage = None

    last_chunk = None

    finish_seen = False

    async for payload in parse_provider_stream(
        lines
    ):

        usage = extract_usage(payload)

        if usage is not None:

            # Keep the latest usage snapshot.
            # Never sum cumulative usage snapshots.
            final_usage = usage

        choices = payload.get("choices")

        if choices is None and usage is not None:

            continue

        if not isinstance(choices, list):

            raise StreamProtocolError(
                "Provider stream is missing choices"
            )

        if not choices:

            continue

        if finish_seen:

            raise StreamProtocolError(
                "Provider sent content after completion"
            )

        if len(choices) != 1:

            raise StreamProtocolError(
                "Multiple streaming choices are unsupported"
            )

        choice = choices[0]

        if not isinstance(choice, dict):

            raise StreamProtocolError(
                "Invalid streaming choice"
            )

        if choice.get("index", 0) != 0:

            raise StreamProtocolError(
                "Unexpected streaming choice index"
            )

        delta = choice.get("delta")

        if not isinstance(delta, dict):

            raise StreamProtocolError(
                "Invalid streaming delta"
            )

        if (
            delta.get("tool_calls")
            or delta.get("function_call")
            or choice.get("finish_reason") == "tool_calls"
        ):

            raise StreamProtocolError(
                "Streaming tool calls are not implemented"
            )

        normalized = {
            **payload,
            "usage": None,
        }

        try:

            chunk = ChatCompletionChunk.model_validate(
                normalized
            )

        except ValidationError:

            raise StreamProtocolError(
                "Invalid provider streaming chunk"
            ) from None

        if last_chunk is not None:

            if (
                chunk.id != last_chunk.id
                or chunk.model != last_chunk.model
            ):

                raise StreamProtocolError(
                    "Provider stream identity changed"
                )

        if chunk.choices[0].finish_reason is not None:

            finish_seen = True

        last_chunk = chunk

        yield chunk

    if last_chunk is None:

        raise StreamProtocolError(
            "Provider returned an empty stream"
        )

    if not finish_seen:

        raise StreamProtocolError(
            "Provider stream has no finish reason"
        )

    if final_usage is None:

        raise StreamProtocolError(
            "Provider stream has no token usage"
        )

    yield ChatCompletionChunk(
        id=last_chunk.id,
        created=last_chunk.created,
        model=last_chunk.model,
        choices=[],
        usage=final_usage,
    )