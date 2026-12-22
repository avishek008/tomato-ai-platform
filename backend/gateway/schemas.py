from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatCompletionRequest(BaseModel):
    model: str = Field(min_length=1)

    messages: list[ChatMessage] = Field(min_length=1)

    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0
    )

    max_tokens: int = Field(
        default=512,
        gt=0
    )

    stream: bool = False

class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str


class ChatChoice(BaseModel):
    index: int = Field(default=0, ge=0)

    message: AssistantMessage

    finish_reason: Literal[
        "stop",
        "length",
        "content_filter"
    ] = "stop"


class TokenUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)

    completion_tokens: int = Field(ge=0)

    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_total_tokens(self) -> Self:
        expected_total = self.prompt_tokens + self.completion_tokens

        if self.total_tokens != expected_total:
            raise ValueError(
                "Total tokens must equal prompt tokens plus completion tokens"
            )

        return self


class ChatCompletionResponse(BaseModel):
    id: str = Field(min_length=1)

    object: Literal["chat.completion"] = "chat.completion"

    created: int = Field(ge=0)

    model: str = Field(min_length=1)

    choices: list[ChatChoice] = Field(min_length=1)

    usage: TokenUsage  