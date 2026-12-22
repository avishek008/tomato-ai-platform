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

    async def chat_completion(
        self,
        request: ChatCompletionRequest
    ) -> ChatCompletionResponse:

        # Simulate an external provider taking 100 milliseconds
        await asyncio.sleep(0.1)

        # Extract the latest message
        last_message = request.messages[-1].content

        # Generate a simulated response
        response_text = f"Mock response: {last_message}"

        # Estimate usage for development purposes
        prompt_tokens = sum(
            len(message.content.split())
            for message in request.messages
        )

        completion_tokens = len(response_text.split())

        total_tokens = prompt_tokens + completion_tokens

        # Create the standardized response
        return ChatCompletionResponse(
            id=f"chatcmpl-{uuid.uuid4().hex}",
            object="chat.completion",
            created=int(time.time()),
            model="mock-model",
            choices=[
                ChatChoice(
                    index=0,
                    message=AssistantMessage(
                        role="assistant",
                        content=response_text
                    ),
                    finish_reason="stop"
                )
            ],
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens
            )
        )