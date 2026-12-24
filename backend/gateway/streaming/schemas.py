from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.gateway.schemas import TokenUsage


class StreamFunctionDelta(BaseModel):

    name: str | None = Field(
        default=None,
        max_length=64,
    )

    arguments: str | None = Field(
        default=None,
        max_length=65536,
    )


class StreamToolCallDelta(BaseModel):

    index: int = Field(
        ge=0,
        le=127,
    )

    id: str | None = Field(
        default=None,
        max_length=512,
    )

    type: Literal["function"] | None = None

    function: StreamFunctionDelta | None = None

    extra_content: dict[str, Any] | None = None


class StreamDelta(BaseModel):

    role: Literal["assistant"] | None = None

    content: str | None = None

    tool_calls: list[StreamToolCallDelta] | None = Field(
        default=None,
        max_length=128,
    )

    extra_content: dict[str, Any] | None = None


class StreamChoice(BaseModel):

    index: int = Field(
        default=0,
        ge=0,
    )

    delta: StreamDelta

    finish_reason: Literal[
        "stop",
        "length",
        "content_filter",
        "tool_calls",
    ] | None = None


class ChatCompletionChunk(BaseModel):

    id: str = Field(min_length=1)

    object: Literal[
        "chat.completion.chunk"
    ] = "chat.completion.chunk"

    created: int = Field(ge=0)

    model: str = Field(min_length=1)

    choices: list[StreamChoice]

    usage: TokenUsage | None = None