import json

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)


SSE_MEDIA_TYPE = "text/event-stream"


SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}


def encode_sse_chunk(
    chunk: ChatCompletionChunk,
) -> bytes:

    payload = chunk.model_dump(
        mode="json",
    )

    for index, choice in enumerate(chunk.choices):

        payload["choices"][index]["delta"] = (
            choice.delta.model_dump(
                mode="json",
                exclude_none=True,
            )
        )

    if payload["usage"] is None:

        payload.pop("usage")

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )

    return (
        f"data: {serialized}\n\n"
    ).encode("utf-8")


def encode_sse_done() -> bytes:

    return b"data: [DONE]\n\n"


def encode_sse_error(
    *,
    message: str,
    code: str,
) -> bytes:

    payload = {
        "error": {
            "message": message,
            "type": "server_error",
            "code": code,
        }
    }

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )

    return (
        f"data: {serialized}\n\n"
    ).encode("utf-8")