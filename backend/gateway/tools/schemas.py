import json

from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


FunctionName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z0-9_-]+$",
    ),
]


class FunctionDefinition(BaseModel):
    """A function made available to an LLM."""

    model_config = ConfigDict(
        extra="forbid",
    )

    name: FunctionName

    description: str | None = Field(
        default=None,
        max_length=4096,
    )

    parameters: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
        }
    )

    strict: bool | None = None

    @field_validator("parameters")
    @classmethod
    def validate_parameters(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:

        if value.get("type") != "object":

            raise ValueError(
                "Function parameters must use object type"
            )

        properties = value.get(
            "properties",
            {},
        )

        if not isinstance(properties, dict):

            raise ValueError(
                "Function properties must be an object"
            )

        required = value.get(
            "required",
            [],
        )

        if not isinstance(required, list):

            raise ValueError(
                "Required parameters must be a list"
            )

        if not all(
            isinstance(name, str)
            for name in required
        ):

            raise ValueError(
                "Required parameter names must be strings"
            )

        if len(required) != len(set(required)):

            raise ValueError(
                "Duplicate required parameters"
            )

        for name in required:

            if name not in properties:

                raise ValueError(
                    "Required parameter is undefined"
                )

        return value


class ToolDefinition(BaseModel):
    """An OpenAI-compatible function tool."""

    model_config = ConfigDict(
        extra="forbid",
    )

    type: Literal["function"] = "function"

    function: FunctionDefinition


class ToolFunctionCall(BaseModel):
    """A function invocation requested by a provider."""

    model_config = ConfigDict(
        extra="forbid",
    )

    name: FunctionName

    arguments: str = Field(
        max_length=65536,
    )

    def parsed_arguments(self) -> dict[str, Any]:

        def reject_constant(value):

            raise ValueError(
                "Non-finite numbers are not allowed"
            )

        def reject_duplicates(pairs):

            result = {}

            for key, value in pairs:

                if key in result:

                    raise ValueError(
                        "Duplicate argument name"
                    )

                result[key] = value

            return result

        try:

            parsed = json.loads(
                self.arguments,
                parse_constant=reject_constant,
                object_pairs_hook=reject_duplicates,
            )

        except (ValueError, RecursionError):

            raise ValueError(
                "Tool arguments must contain valid JSON"
            ) from None

        if not isinstance(parsed, dict):

            raise ValueError(
                "Tool arguments must be a JSON object"
            )

        return parsed


class ToolCall(BaseModel):
    """A complete provider-generated tool call."""

    id: str = Field(
        min_length=1,
        max_length=512,
    )

    type: Literal["function"] = "function"

    function: ToolFunctionCall

    extra_content: dict[str, Any] | None = None


class NamedFunctionChoice(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    name: FunctionName


class NamedToolChoice(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    type: Literal["function"] = "function"

    function: NamedFunctionChoice


ToolChoice = (
    Literal["none", "auto", "required"]
    | NamedToolChoice
)


class ToolConfiguration(BaseModel):
    """Validate tool definitions and selection policy."""

    tools: list[ToolDefinition] | None = Field(
        default=None,
        min_length=1,
        max_length=128,
    )

    tool_choice: ToolChoice | None = None

    parallel_tool_calls: bool | None = None

    @model_validator(mode="after")
    def validate_tool_configuration(self) -> Self:

        if not self.tools:

            if self.tool_choice not in (
                None,
                "none",
            ):

                raise ValueError(
                    "Tool choice requires tool definitions"
                )

            if self.parallel_tool_calls is not None:

                raise ValueError(
                    "Parallel tool calls require tools"
                )

            return self

        names = [
            tool.function.name
            for tool in self.tools
        ]

        if len(names) != len(set(names)):

            raise ValueError(
                "Duplicate function names are not allowed"
            )

        if isinstance(
            self.tool_choice,
            NamedToolChoice,
        ):

            selected = self.tool_choice.function.name

            if selected not in names:

                raise ValueError(
                    "Selected function is not defined"
                )

        return self


class ToolResultMessage(BaseModel):
    """A tool result returned by the calling application."""

    model_config = ConfigDict(
        extra="forbid",
    )

    role: Literal["tool"] = "tool"

    tool_call_id: str = Field(
        min_length=1,
        max_length=512,
    )

    content: str = Field(
        max_length=262144,
    )