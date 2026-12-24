from dataclasses import dataclass, field

from typing import Any

from pydantic import ValidationError

from backend.gateway.tools.schemas import (
    ToolCall,
    ToolFunctionCall,
)

from backend.gateway.streaming.schemas import (
    StreamToolCallDelta,
)


class ToolAssemblyError(ValueError):
    """Streaming tool fragments could not be assembled."""


@dataclass
class PartialToolCall:

    call_id: str | None = None

    name: str = ""

    arguments: list[str] = field(
        default_factory=list
    )

    argument_length: int = 0

    extra_content: dict[str, Any] | None = None


class ToolCallAccumulator:

    MAX_CALLS = 128

    MAX_ARGUMENT_LENGTH = 65536

    MAX_TOTAL_ARGUMENT_LENGTH = 262144

    def __init__(self):

        self._calls: dict[int, PartialToolCall] = {}

        self._total_argument_length = 0

        self._finished = False

    @property
    def has_calls(self) -> bool:

        return bool(self._calls)

    def add(
        self,
        delta: StreamToolCallDelta,
    ) -> None:

        if self._finished:

            raise ToolAssemblyError(
                "Tool assembly already completed"
            )

        index = delta.index

        if index not in self._calls:

            if len(self._calls) >= self.MAX_CALLS:

                raise ToolAssemblyError(
                    "Too many tool calls"
                )

            self._calls[index] = PartialToolCall()

        partial = self._calls[index]

        if delta.id is not None:

            if not delta.id:

                raise ToolAssemblyError(
                    "Empty tool call ID"
                )

            if (
                partial.call_id is not None
                and partial.call_id != delta.id
            ):

                raise ToolAssemblyError(
                    "Tool call ID changed during streaming"
                )

            partial.call_id = delta.id

        if delta.extra_content is not None:

            if (
                partial.extra_content is not None
                and partial.extra_content
                != delta.extra_content
            ):

                raise ToolAssemblyError(
                    "Tool metadata changed during streaming"
                )

            partial.extra_content = delta.extra_content

        if delta.function is None:

            return

        if delta.function.name:

            partial.name += delta.function.name

            if len(partial.name) > 64:

                raise ToolAssemblyError(
                    "Function name exceeds size limit"
                )

        fragment = delta.function.arguments

        if fragment is not None:

            length = len(fragment)

            if (
                partial.argument_length + length
                > self.MAX_ARGUMENT_LENGTH
            ):

                raise ToolAssemblyError(
                    "Tool arguments exceed size limit"
                )

            if (
                self._total_argument_length + length
                > self.MAX_TOTAL_ARGUMENT_LENGTH
            ):

                raise ToolAssemblyError(
                    "Combined tool arguments exceed size limit"
                )

            if fragment:

                partial.arguments.append(fragment)

            partial.argument_length += length

            self._total_argument_length += length

    def finalize(self) -> list[ToolCall]:

        if self._finished:

            raise ToolAssemblyError(
                "Tool assembly already completed"
            )

        self._finished = True

        if not self._calls:

            raise ToolAssemblyError(
                "No tool calls were received"
            )

        indexes = sorted(self._calls)

        if indexes != list(range(len(indexes))):

            raise ToolAssemblyError(
                "Missing tool call index"
            )

        completed = []

        seen_ids = set()

        for index in indexes:

            partial = self._calls[index]

            if not partial.call_id:

                raise ToolAssemblyError(
                    "Missing tool call ID"
                )

            if partial.call_id in seen_ids:

                raise ToolAssemblyError(
                    "Duplicate tool call ID"
                )

            seen_ids.add(partial.call_id)

            if not partial.name:

                raise ToolAssemblyError(
                    "Missing function name"
                )

            try:

                function = ToolFunctionCall(
                    name=partial.name,
                    arguments="".join(
                        partial.arguments
                    ),
                )

                # Validate only once all fragments
                # have been received.
                function.parsed_arguments()

                call = ToolCall(
                    id=partial.call_id,
                    type="function",
                    function=function,
                    extra_content=partial.extra_content,
                )

            except (ValidationError, ValueError):

                raise ToolAssemblyError(
                    "Invalid completed tool call"
                ) from None

            completed.append(call)

        return completed