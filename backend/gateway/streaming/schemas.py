from typing import Literal

from pydantic import BaseModel, Field

from backend.gateway.schemas import TokenUsage


class StreamDelta(BaseModel):

    role: Literal["assistant"] | None = None

    content: str | None = None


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