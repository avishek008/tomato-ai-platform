import asyncio
import time
import uuid

from backend.gateway.providers.base import BaseLLMProvider

from backend.gateway.schemas import (
    AssistantMessage,
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    TokenUsage,
)


class MockProvider(BaseLLMProvider):

    def __init__(self, model_name: str = "mock-model"):
        self.model_name = model_name

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:

        await asyncio.sleep(0.1)

        last_message = request.messages[-1].content

        response_text = f"Mock response: {last_message}"

        prompt_tokens = sum(
            len(message.content.split())
            for message in request.messages
        )

        completion_tokens = len(response_text.split())

        total_tokens = prompt_tokens + completion_tokens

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
                        content=response_text,
                    ),
                    finish_reason="stop",
                )
            ],
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            ),
        )