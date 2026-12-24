"""Single-loop, best-effort delivery. Budget records remain authoritative."""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite

from .events import RequestTrace

Sink = Callable[[tuple[RequestTrace, ...]], Awaitable[None]]


@dataclass(slots=True)
class TraceStats:
    accepted: int = 0
    written: int = 0
    failed: int = 0
    dropped_full: int = 0
    dropped_inactive: int = 0
    abandoned: int = 0


class TracePipeline:
    """Use one instance per application lifespan with a cancellation-aware async sink."""

    def __init__(self, sink: Sink, *, capacity=512, batch_size=32, write_timeout=2.0):
        if any(type(n) is not int or n <= 0 for n in (capacity, batch_size)):
            raise ValueError("Capacity and batch size must be positive integers")
        if not isfinite(write_timeout) or write_timeout <= 0:
            raise ValueError("Invalid write timeout")
        self.stats = TraceStats()
        self._sink = sink
        self._queue = asyncio.Queue(maxsize=capacity)
        self._batch_size = batch_size
        self._timeout = write_timeout
        self._worker = None
        self._closed = False

    def start(self):
        if self._closed or self._worker is not None:
            raise RuntimeError("Trace pipeline cannot be restarted")
        self._worker = asyncio.get_running_loop().create_task(self._run())

    def offer(self, event: RequestTrace) -> bool:
        if type(event) is not RequestTrace:
            raise TypeError("Expected validated RequestTrace")
        if self._closed or self._worker is None or self._worker.done():
            self.stats.dropped_inactive += 1
            return False
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            self.stats.dropped_full += 1
            return False
        self.stats.accepted += 1
        return True

    async def _run(self):
        while True:
            batch = [await self._queue.get()]
            while len(batch) < self._batch_size:
                try:
                    batch.append(self._queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            try:
                async with asyncio.timeout(self._timeout):
                    await self._sink(tuple(batch))
            except asyncio.CancelledError:
                self.stats.abandoned += len(batch)
                raise
            except Exception:
                # Never log sink exception strings or the event payload.
                self.stats.failed += len(batch)
            else:
                self.stats.written += len(batch)
            finally:
                for _ in batch:
                    self._queue.task_done()
            await asyncio.sleep(0)

    async def close(self, timeout=3.0):
        if not isfinite(timeout) or timeout < 0:
            raise ValueError("Invalid drain timeout")
        self._closed = True
        if self._worker is None:
            return
        try:
            async with asyncio.timeout(timeout):
                await self._queue.join()
        except TimeoutError:
            pass
        finally:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            while not self._queue.empty():
                self._queue.get_nowait()
                self._queue.task_done()
                self.stats.abandoned += 1
