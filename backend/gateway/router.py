from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from backend.gateway.providers.base import BaseLLMProvider
from backend.gateway.providers.mock_provider import MockProvider

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


router = APIRouter(
    prefix="/v1",
    tags=["Chat Completions"],
)


def get_provider() -> BaseLLMProvider:
    return MockProvider()


@router.post(
    "/chat/completions",
    response_model=ChatCompletionResponse,
)
async def chat_completions(
    request: ChatCompletionRequest,
    provider: Annotated[BaseLLMProvider, Depends(get_provider)],
) -> ChatCompletionResponse:

    if request.stream:
        raise HTTPException(
            status_code=501,
            detail="Streaming is not implemented yet",
        )

    response = await provider.chat_completion(request)

    return response