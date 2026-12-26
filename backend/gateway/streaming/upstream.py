import logging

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
    StreamToolCallDelta,
)

from backend.gateway.tools.accumulator import (
    ToolAssemblyError,
    ToolCallAccumulator,
)

logger = logging.getLogger(
    "tomato.streaming.upstream"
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

    except ValidationError as exc:

        issues = [
            {
                "location": error["loc"],
                "type": error["type"],
            }
            for error in exc.errors(
                include_input=False,
                include_context=False,
                include_url=False,
            )
        ]

        logger.warning(
            "Provider usage validation failed "
            "issues=%s",
            issues,
        )

        raise StreamProtocolError(
            "Invalid provider streaming usage"
        ) from None

class ToolIndexNormalizer:
    """Normalize unambiguous provider tool-call indexes."""

    def __init__(
        self,
        *,
        allow_missing_index: bool = False,
    ):

        self.allow_missing_index = allow_missing_index

        self.explicit_index_seen = False

        self.implicit_index_used = False

    def normalize(
        self,
        delta: dict[str, Any],
    ) -> dict[str, Any]:

        calls = delta.get("tool_calls")

        if not calls:
            return delta

        if not isinstance(calls, list):

            raise StreamProtocolError(
                "Invalid streaming tool calls"
            )

        if not all(
            isinstance(call, dict)
            for call in calls
        ):

            raise StreamProtocolError(
                "Invalid streaming tool call"
            )

        missing_index = any(
            "index" not in call
            for call in calls
        )

        if self.implicit_index_used:

            raise StreamProtocolError(
                "Additional tool calls after implicit index"
            )

        # Preserve explicitly indexed calls.
        if not missing_index:

            self.explicit_index_seen = True

            return delta

        # Strict behaviour for providers that
        # require explicit streaming indexes.
        if not self.allow_missing_index:

            raise StreamProtocolError(
                "Missing streaming tool call index"
            )

        # Never guess indexes for parallel calls.
        if len(calls) != 1:

            raise StreamProtocolError(
                "Ambiguous streaming tool call indexes"
            )

        if self.explicit_index_seen:

            raise StreamProtocolError(
                "Cannot mix explicit and implicit tool indexes"
            )

        call = calls[0]

        # A missing index is accepted only for
        # one complete, independently valid call.
        normalized_call = {
            **call,
            "index": 0,
        }

        try:

            tool_delta = StreamToolCallDelta.model_validate(
                normalized_call,
                strict=True,
            )

            accumulator = ToolCallAccumulator()

            accumulator.add(tool_delta)

            accumulator.finalize()

        except (
            ValidationError,
            ToolAssemblyError,
            RecursionError,
        ):

            raise StreamProtocolError(
                "Incomplete tool call without index"
            ) from None

        self.implicit_index_used = True

        return {
            **delta,
            "tool_calls": [
                normalized_call
            ],
        }


def _is_openrouter_usage_trailer(
    payload: dict[str, Any],
    last_chunk: ChatCompletionChunk,
) -> bool:
    """Accept only an empty repeat of the completed choice with validated usage."""
    if (
        payload.get("id") != last_chunk.id
        or payload.get("model") != last_chunk.model
        or last_chunk.choices[0].finish_reason not in ("tool_calls", "stop")
        or len(payload["choices"]) != 1
    ):
        return False

    choice = payload["choices"][0]
    if not isinstance(choice, dict):
        return False
    if (
        type(choice.get("index")) is not int
        or choice["index"] != 0
        or choice.get("finish_reason") != last_chunk.choices[0].finish_reason
        or choice.get("logprobs") is not None
        or set(choice) - {"index", "delta", "finish_reason", "native_finish_reason", "logprobs"}
    ):
        return False

    delta = choice.get("delta")
    return (
        isinstance(delta, dict)
        and not (set(delta) - {"role", "content", "reasoning", "reasoning_details", "tool_calls"})
        and delta.get("reasoning") in (None, "")
        and delta.get("reasoning_details") in (None, [])
        and delta.get("tool_calls") in (None, [])
        and delta.get("role") in (None, "assistant")
        and delta.get("content") in (None, "")
    )


async def normalize_provider_stream(
    lines: AsyncIterable[str],
    *,
    allow_missing_tool_index: bool = False,
    allow_openrouter_usage_trailer: bool = False,
) -> AsyncIterator[ChatCompletionChunk]:

    tool_index_normalizer = ToolIndexNormalizer(
        allow_missing_index=allow_missing_tool_index,
    )

    final_usage = None

    last_chunk = None

    finish_seen = False
    trailer_seen = False
    saw_tool_delta = False

    async for payload in parse_provider_stream(
        lines
    ):

        if trailer_seen:
            raise StreamProtocolError("Provider sent data after final usage")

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
            # extract_usage already validated the snapshot. Emit it once after DONE.
            if (
                allow_openrouter_usage_trailer
                and usage is not None
                and last_chunk is not None
                and (not saw_tool_delta or last_chunk.choices[0].finish_reason == "tool_calls")
                and _is_openrouter_usage_trailer(payload, last_chunk)
            ):
                trailer_seen = True
                continue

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

        # Legacy function_call streaming is unsupported.
        if delta.get("function_call") is not None:

            raise StreamProtocolError(
                "Legacy function_call streaming is unsupported"
            )

        # Normalize every valid delta, including
        # text, role, tool calls and empty deltas.
        normalized_delta = tool_index_normalizer.normalize(
            delta
        )

        if normalized_delta.get("tool_calls"):
            saw_tool_delta = True

        normalized_choice = {
            **choice,
            "delta": normalized_delta,
        }

        normalized = {
            **payload,
            "choices": [
                normalized_choice
            ],
            "usage": None,
        }

        try:

            chunk = ChatCompletionChunk.model_validate(
                normalized
            )


        except ValidationError as exc:

            issues = [
                {
                    "location": error["loc"],
                    "type": error["type"],
                }
                for error in exc.errors(
                    include_input=False,
                    include_context=False,
                    include_url=False,
                )
            ]

            logger.warning(
                "Provider chunk validation failed "
                "issues=%s",
                issues,
            )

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

        current_choice = chunk.choices[0]
        reason = current_choice.finish_reason

        if reason is not None:
            finish_seen = True

            if allow_missing_tool_index:
                logger.info(
                    "Provider finish_reason=%s implicit_index=%s explicit_index=%s",
                    reason,
                    tool_index_normalizer.implicit_index_used,
                    tool_index_normalizer.explicit_index_seen,
                )

                # The implicit path has already validated exactly one
                # complete call. The executor still checks tool permissions.
                if tool_index_normalizer.implicit_index_used:
                    if reason == "stop":
                        logger.warning(
                            "Normalized provider finish_reason=stop to "
                            "tool_calls for a complete unindexed tool call"
                        )
                        current_choice.finish_reason = "tool_calls"
                    elif reason != "tool_calls":
                        logger.warning(
                            "Preserving provider finish_reason=%s "
                            "after an unindexed tool call",
                            reason,
                        )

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
