from abc import ABC, abstractmethod

from collections.abc import AsyncIterator

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)


class BaseLLMProvider(ABC):

    @abstractmethod
    async def chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:

        raise NotImplementedError

    def stream_chat_completion(
        self,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatCompletionChunk]:

        raise NotImplementedError(
            "Streaming is not supported by this provider"
        )