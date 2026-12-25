"""One final trace per chat endpoint invocation. Never inspect request or response bodies."""
import asyncio
import logging
from time import monotonic_ns

from starlette.requests import ClientDisconnect

from .events import RequestTrace

log = logging.getLogger(__name__)
_KEY = "tomato.trace_context"


def bind_trace(scope, budget, streaming):
    scope[_KEY] = (budget, streaming)


def stream_failed(scope):
    scope["tomato.stream_failed"] = True


class TraceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = monotonic_ns()
        status = None
        headers = {}
        finished = disconnected = crashed = False

        async def watch_receive():
            nonlocal disconnected
            message = await receive()
            if message["type"] == "http.disconnect" and not finished:
                disconnected = True
            return message

        async def watch_send(message):
            nonlocal status, headers, finished, disconnected
            kind = message["type"]
            captured = {}
            if kind == "http.response.start" and _KEY in scope:
                budget, _ = scope[_KEY]
                raw = list(message.get("headers", []))
                for key, value in raw:
                    if key.lower() in (b"x-tomato-provider", b"x-tomato-cache",
                                       b"x-tomato-fallback", b"x-tomato-request-id"):
                        captured[key.lower()] = value.decode("latin1")
                if b"x-tomato-request-id" not in captured:
                    raw.append((b"x-tomato-request-id", str(budget.request_id).encode("ascii")))
                    message = dict(message, headers=raw)
            try:
                await send(message)
            except OSError:
                disconnected = True
                raise
            if kind == "http.response.start":
                status, headers = message["status"], captured
            elif kind == "http.response.body" and not message.get("more_body", False):
                finished = True

        try:
            await self.app(scope, watch_receive, watch_send)
        except (asyncio.CancelledError, ClientDisconnect):
            disconnected = True
            raise
        except Exception:
            crashed = True
            raise
        finally:
            if _KEY in scope:
                try:
                    budget, streaming = scope.pop(_KEY)
                    if scope.pop("tomato.stream_failed", False):
                        outcome = "error"
                    elif disconnected:
                        outcome = "cancelled"
                    elif crashed or not finished or status is None or status >= 500:
                        outcome = "error"
                    elif status >= 400:
                        outcome = "rejected"
                    else:
                        outcome = "success"
                    pipeline = getattr(scope["app"].state, "trace_pipeline", None)
                    if pipeline is not None:
                        pipeline.offer(RequestTrace(
                            request_id=budget.request_id, team_id=budget.tenant.team_id,
                            api_key_id=budget.tenant.api_key_id, http_status=status,
                            outcome=outcome, streaming=streaming,
                            duration_ms=(monotonic_ns() - started) // 1_000_000,
                            attempts=budget.attempt_number,
                            provider=headers.get(b"x-tomato-provider"),
                            fallback=headers.get(b"x-tomato-fallback") == "true",
                            cache=headers.get(b"x-tomato-cache", "BYPASS" if streaming else None),
                        ))
                except Exception as exc:
                    log.warning("Trace submission failed (%s)", type(exc).__name__)
