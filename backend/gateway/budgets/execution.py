from uuid import UUID, uuid4

import httpx

from sqlalchemy.ext.asyncio import AsyncSession

from backend.gateway.auth import TenantContext

from backend.gateway.budgets.service import (
    BudgetService,
    budget_service,
)

from backend.gateway.routing.metadata import (
    ProviderMetadata,
)

from backend.gateway.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
)


class RequestBudget:
    """Manage accounting for one gateway request."""

    def __init__(
        self,
        session: AsyncSession,
        tenant: TenantContext,
        service: BudgetService = budget_service,
    ):

        self.session = session

        self.tenant = tenant

        self.service = service

        self.request_id = uuid4()

        self.attempt_number = 0

    @staticmethod
    def estimate_input_tokens(
        request: ChatCompletionRequest,
        provider: ProviderMetadata,
    ) -> int:

        if request.has_tool_context():

            serialized = request.model_dump_json(
                include={
                    "messages",
                    "tools",
                    "tool_choice",
                    "parallel_tool_calls",
                },
                exclude_none=True,
            )

            serialized_bytes = len(
                serialized.encode("utf-8")
            )

            message_overhead = (
                32 * len(request.messages)
            )

            tool_overhead = (
                64 * len(request.tools or [])
            )

            return (
                serialized_bytes
                + message_overhead
                + tool_overhead
                + 128
            )

        if provider.name in (
            "mock-primary",
            "mock-secondary",
        ):

            return sum(
                len((message.content or "").split())
                for message in request.messages
            )

        content_bytes = sum(
            len(
                (message.content or "").encode(
                    "utf-8"
                )
            )
            for message in request.messages
        )

        message_overhead = (
            32 * len(request.messages)
        )

        return (
            content_bytes
            + message_overhead
            + 128
        )

    async def reserve(
        self,
        provider: ProviderMetadata,
        request: ChatCompletionRequest,
    ) -> UUID:

        self.attempt_number += 1

        input_tokens = self.estimate_input_tokens(
            request=request,
            provider=provider,
        )

        return await self.service.reserve(
            self.session,
            team_id=self.tenant.team_id,
            api_key_id=self.tenant.api_key_id,
            request_id=self.request_id,
            attempt_number=self.attempt_number,
            provider=provider,
            input_tokens=input_tokens,
            max_output_tokens=request.max_tokens,
        )

    async def settle(
        self,
        reservation_id: UUID,
        completion: ChatCompletionResponse,
    ):

        usage = completion.usage

        return await self.service.settle(
            self.session,
            team_id=self.tenant.team_id,
            reservation_id=reservation_id,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
        )

    async def release(
        self,
        reservation_id: UUID,
    ) -> None:

        await self.service.release(
            self.session,
            team_id=self.tenant.team_id,
            reservation_id=reservation_id,
        )

    async def mark_pending(
        self,
        reservation_id: UUID,
    ) -> None:

        await self.service.mark_pending_reconciliation(
            self.session,
            team_id=self.tenant.team_id,
            reservation_id=reservation_id,
        )

    async def handle_failure(
        self,
        reservation_id: UUID,
        error: BaseException,
    ) -> None:

        if isinstance(error, httpx.HTTPStatusError):

            status = error.response.status_code

            # Explicit rejection before inference.
            if status in (
                400,
                401,
                403,
                404,
                422,
                429,
            ):

                await self.release(
                    reservation_id
                )

                return

        # The provider may already have processed
        # a request whose response was lost.

        await self.mark_pending(
            reservation_id
        )