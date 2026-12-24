from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    Field,
    model_validator,
)

from backend.gateway.tools.schemas import (
    ToolCall,
    ToolConfiguration,
)


class ChatMessage(BaseModel):

    role: Literal[
        "system",
        "user",
        "assistant",
        "tool",
    ]

    content: str | None = None

    tool_calls: list[ToolCall] | None = Field(
        default=None,
        min_length=1,
        max_length=128,
    )

    tool_call_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
    )

    extra_content: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_message(self) -> Self:

        if self.role in ("system", "user"):

            if not self.content:

                raise ValueError(
                    "System and user messages require content"
                )

            if (
                self.tool_calls is not None
                or self.tool_call_id is not None
                or self.extra_content is not None
            ):

                raise ValueError(
                    "Unexpected tool metadata"
                )

        elif self.role == "assistant":

            if not self.content and not self.tool_calls:

                raise ValueError(
                    "Assistant requires content or tool calls"
                )

            if self.tool_call_id is not None:

                raise ValueError(
                    "Assistant cannot contain tool_call_id"
                )

            if self.tool_calls:

                ids = [
                    call.id
                    for call in self.tool_calls
                ]

                if len(ids) != len(set(ids)):

                    raise ValueError(
                        "Duplicate assistant tool call IDs"
                    )

        elif self.role == "tool":

            if self.tool_call_id is None:

                raise ValueError(
                    "Tool result requires tool_call_id"
                )

            if self.content is None:

                raise ValueError(
                    "Tool result requires content"
                )

            if (
                self.tool_calls is not None
                or self.extra_content is not None
            ):

                raise ValueError(
                    "Tool results cannot contain tool calls"
                )

        return self


class ChatCompletionRequest(ToolConfiguration):

    response_format: dict[str, Any] | None = None

    model: str = Field(
        min_length=1
    )

    messages: list[ChatMessage] = Field(
        min_length=1
    )

    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
    )

    max_tokens: int = Field(
        default=512,
        gt=0,
    )

    stream: bool = False

    @model_validator(mode="after")
    def validate_tool_history(self) -> Self:

        pending: set[str] = set()

        seen: set[str] = set()

        for message in self.messages:

            if message.role == "tool":

                if message.tool_call_id not in pending:

                    raise ValueError(
                        "Tool result has no matching pending call"
                    )

                pending.remove(
                    message.tool_call_id
                )

                continue

            if pending:

                raise ValueError(
                    "Previous tool calls require results"
                )

            if (
                message.role == "assistant"
                and message.tool_calls
            ):

                for call in message.tool_calls:

                    if call.id in seen:

                        raise ValueError(
                            "Tool call ID already used"
                        )

                    seen.add(call.id)

                    pending.add(call.id)

        if pending:

            raise ValueError(
                "Missing tool execution results"
            )

        return self

    def has_tool_context(self) -> bool:

        return bool(
            self.tools
            or self.tool_choice is not None
            or self.parallel_tool_calls is not None
            or any(
                message.role == "tool"
                or message.tool_calls
                or message.extra_content
                for message in self.messages
            )
        )

    def routing_input_tokens(self) -> int:

        if self.has_tool_context():

            serialized = self.model_dump_json(
                include={
                    "messages",
                    "tools",
                    "tool_choice",
                    "parallel_tool_calls",
                },
                exclude_none=True,
            )

            return len(
                serialized.encode("utf-8")
            )

        return sum(
            len((message.content or "").split())
            for message in self.messages
        )


class AssistantMessage(BaseModel):

    role: Literal["assistant"] = "assistant"

    content: str | None = None

    tool_calls: list[ToolCall] | None = Field(
        default=None,
        min_length=1,
        max_length=128,
    )

    extra_content: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_assistant(self) -> Self:

        if (
            self.content is None
            and not self.tool_calls
        ):

            raise ValueError(
                "Assistant requires content or tool calls"
            )

        if self.tool_calls:

            ids = [
                call.id
                for call in self.tool_calls
            ]

            if len(ids) != len(set(ids)):

                raise ValueError(
                    "Duplicate tool call IDs"
                )

        return self


class ChatChoice(BaseModel):

    index: int = Field(
        default=0,
        ge=0,
    )

    message: AssistantMessage

    finish_reason: Literal[
        "stop",
        "length",
        "content_filter",
        "tool_calls",
    ] = "stop"

    @model_validator(mode="after")
    def validate_finish_reason(self) -> Self:

        if (
            self.finish_reason == "tool_calls"
            and not self.message.tool_calls
        ):

            raise ValueError(
                "Tool finish reason requires tool calls"
            )

        if (
            self.message.tool_calls
            and self.finish_reason
            not in ("tool_calls", "length")
        ):

            raise ValueError(
                "Unexpected finish reason for tool calls"
            )

        return self


class TokenUsage(BaseModel):

    prompt_tokens: int = Field(ge=0)

    completion_tokens: int = Field(ge=0)

    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_total_tokens(self) -> Self:

        expected_total = (
            self.prompt_tokens
            + self.completion_tokens
        )

        if self.total_tokens != expected_total:

            raise ValueError(
                "Total tokens must equal prompt tokens "
                "plus completion tokens"
            )

        return self


class ChatCompletionResponse(BaseModel):

    id: str = Field(min_length=1)

    object: Literal[
        "chat.completion"
    ] = "chat.completion"

    created: int = Field(ge=0)

    model: str = Field(min_length=1)

    choices: list[ChatChoice] = Field(
        min_length=1
    )

    usage: TokenUsage