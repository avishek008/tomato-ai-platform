from abc import ABC, abstractmethod

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


class BaseLLMProvider(ABC):

    @abstractmethod
    async def chat_completion(
        self,
        request: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        raise NotImplementedError