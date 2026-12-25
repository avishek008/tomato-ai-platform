import asyncio
import re
import time
import uuid

from collections.abc import AsyncIterator

from backend.gateway.providers.base import (
    BaseLLMProvider,
)

from backend.gateway.schemas import (
    AssistantMessage,
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    TokenUsage,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
    StreamChoice,
    StreamDelta,
)


class MockProvider(BaseLLMProvider):

    def __init__(
        self,
        model_name: str = "mock-model",
        stream_delay: float = 0.03,
    ):

        if stream_delay < 0:

            raise ValueError(
                "Streaming delay cannot be negative"
            )

        self.model_name = model_name

        self.stream_delay = stream_delay

    @staticmethod
    def _generate_response(
        request: ChatCompletionRequest,
    ) -> tuple[str, str, TokenUsage]:

        last_message = (
            request.messages[-1].content or ""
        )

        response_text = (
            f"Mock response: {last_message}"
        )

        # Echo the supplied candidate for deterministic structured-output checks.
        if request.response_format and request.response_format.get("type") in (
            "json_object", "json_schema"
        ):
            response_text = last_message

        prompt_tokens = request.routing_input_tokens()

        words = response_text.split()

        if len(words) > request.max_tokens:

            response_text = " ".join(
                words[:request.max_tokens]
            )

            finish_reason = "length"

        else:

            finish_reason = "stop"

        completion_tokens = len(
            response_text.split()
        )

        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=(
                prompt_tokens + completion_tokens
            ),
        )

        return response_text, finish_reason, usage

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:

        await asyncio.sleep(0.1)

        from .mock_refund import demo_turn
        demo = demo_turn(request)
        if demo is not None:
            prompt = request.routing_input_tokens()
            count = len(str(demo).split())
            if count <= request.max_tokens:
                return ChatCompletionResponse(
                    id=f"chatcmpl-{uuid.uuid4().hex}", created=int(time.time()),
                    model=self.model_name, choices=[ChatChoice(
                        message=AssistantMessage(**demo),
                        finish_reason="tool_calls" if "tool_calls" in demo else "stop",
                    )], usage=TokenUsage(prompt_tokens=prompt, completion_tokens=count,
                                        total_tokens=prompt+count),
                )


        content, finish_reason, usage = (
            self._generate_response(request)
        )

        return ChatCompletionResponse(
            id=f"chatcmpl-{uuid.uuid4().hex}",
            object="chat.completion",
            created=int(time.time()),
            model=self.model_name,
            choices=[
                ChatChoice(
                    index=0,
                    message=AssistantMessage(
                        role="assistant",
                        content=content,
                    ),
                    finish_reason=finish_reason,
                )
            ],
            usage=usage,
        )

    async def stream_chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatCompletionChunk]:

        completion_id = (
            f"chatcmpl-{uuid.uuid4().hex}"
        )

        created = int(time.time())

        content, finish_reason, usage = (
            self._generate_response(request)
        )

        # Initial assistant role.
        yield ChatCompletionChunk(
            id=completion_id,
            created=created,
            model=self.model_name,
            choices=[
                StreamChoice(
                    index=0,
                    delta=StreamDelta(
                        role="assistant"
                    ),
                    finish_reason=None,
                )
            ],
        )

        # Preserve whitespace while emitting
        # incremental text fragments.
        fragments = re.finditer(
            r"\s*\S+|\s+$",
            content,
        )

        for fragment in fragments:

            await asyncio.sleep(
                self.stream_delay
            )

            yield ChatCompletionChunk(
                id=completion_id,
                created=created,
                model=self.model_name,
                choices=[
                    StreamChoice(
                        index=0,
                        delta=StreamDelta(
                            content=fragment.group()
                        ),
                        finish_reason=None,
                    )
                ],
            )

        # Finish reason.
        yield ChatCompletionChunk(
            id=completion_id,
            created=created,
            model=self.model_name,
            choices=[
                StreamChoice(
                    index=0,
                    delta=StreamDelta(),
                    finish_reason=finish_reason,
                )
            ],
        )

        # Final provider usage.
        yield ChatCompletionChunk(
            id=completion_id,
            created=created,
            model=self.model_name,
            choices=[],
            usage=usage,
        )