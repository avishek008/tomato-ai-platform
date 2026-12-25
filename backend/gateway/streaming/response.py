import asyncio
import logging

from collections.abc import AsyncGenerator

import anyio

from fastapi.responses import StreamingResponse
from backend.gateway.tracing.middleware import stream_failed

from sqlalchemy.exc import SQLAlchemyError

from backend.gateway.budgets.exceptions import (
    BudgetError,
)

from backend.gateway.streaming.executor import (
    StreamingExecutionError,
)

from backend.gateway.streaming.schemas import (
    ChatCompletionChunk,
)

from backend.gateway.streaming.sse import (
    SSE_HEADERS,
    SSE_MEDIA_TYPE,
    encode_sse_chunk,
    encode_sse_done,
    encode_sse_error,
)


logger = logging.getLogger(
    "tomato.streaming"
)


StreamItem = tuple[
    ChatCompletionChunk,
    str,
    bool,
]


class GatewayStreamingResponse(StreamingResponse):
    """Own the streaming executor until HTTP delivery ends."""

    def __init__(
        self,
        *,
        stream: AsyncGenerator[StreamItem, None],
        first: StreamItem,
        request_id: str,
        headers: dict[str, str],
    ):

        self._trace_error = False
        self.gateway_stream = stream

        self.first = first

        self.request_id = request_id

        super().__init__(
            content=self.generate_events(),
            media_type=SSE_MEDIA_TYPE,
            headers={
                **SSE_HEADERS,
                **headers,
            },
        )

    async def generate_events(
        self,
    ) -> AsyncGenerator[bytes, None]:

        try:

            first_chunk, _, _ = self.first

            yield encode_sse_chunk(first_chunk)

            async for chunk, _, _ in self.gateway_stream:

                yield encode_sse_chunk(chunk)

        except asyncio.CancelledError:

            raise

        except StreamingExecutionError:

            logger.warning(
                "Provider stream interrupted request_id=%s",
                self.request_id,
            )

            self._trace_error = True
            yield encode_sse_error(
                message="Provider stream interrupted",
                code="stream_interrupted",
            )

            return

        except (BudgetError, SQLAlchemyError):

            logger.error(
                "Streaming settlement failed request_id=%s",
                self.request_id,
            )

            self._trace_error = True
            yield encode_sse_error(
                message="Budget accounting unavailable",
                code="budget_service_unavailable",
            )

            return

        except Exception as exc:

            logger.error(
                "Streaming failure request_id=%s error_type=%s",
                self.request_id,
                type(exc).__name__,
            )

            self._trace_error = True
            yield encode_sse_error(
                message="Streaming response failed",
                code="stream_error",
            )

            return

        # Successful completion only.
        yield encode_sse_done()

    async def __call__(
        self,
        scope,
        receive,
        send,
    ):

        try:

            await super().__call__(
                scope,
                receive,
                send,
            )

        finally:

            if self._trace_error:
                stream_failed(scope)

            # Also close the executor if the client
            # disconnects before consuming the first event.

            with anyio.move_on_after(
                12,
                shield=True,
            ) as cleanup:

                try:

                    await self.gateway_stream.aclose()

                except Exception as exc:

                    logger.error(
                        "Stream cleanup failed "
                        "request_id=%s error_type=%s",
                        self.request_id,
                        type(exc).__name__,
                    )

            if cleanup.cancel_called:

                logger.error(
                    "Stream cleanup timed out request_id=%s",
                    self.request_id,
                )