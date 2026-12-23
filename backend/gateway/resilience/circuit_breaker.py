import time

from collections.abc import Callable
from enum import Enum


class CircuitState(str, Enum):

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:

    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ):

        if failure_threshold < 1:
            raise ValueError(
                "Failure threshold must be positive"
            )

        if recovery_timeout <= 0:
            raise ValueError(
                "Recovery timeout must be positive"
            )

        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.clock = clock

        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.opened_at = 0.0

        # Ignore stale results from earlier circuit states
        self.generation = 0

    def acquire(self) -> int | None:

        if self.state == CircuitState.CLOSED:
            return self.generation

        if self.state == CircuitState.HALF_OPEN:
            return None

        elapsed = self.clock() - self.opened_at

        if elapsed >= self.recovery_timeout:

            self.state = CircuitState.HALF_OPEN
            self.generation += 1

            return self.generation

        return None

    def record_success(self, generation: int) -> None:

        if generation != self.generation:
            return

        if self.state == CircuitState.HALF_OPEN:
            self.generation += 1

        self.failure_count = 0
        self.state = CircuitState.CLOSED
        self.opened_at = 0.0

    def record_failure(self, generation: int) -> None:

        if generation != self.generation:
            return

        self.failure_count += 1

        if (
            self.state == CircuitState.HALF_OPEN
            or self.failure_count >= self.failure_threshold
        ):

            self.state = CircuitState.OPEN

            self.opened_at = self.clock()

            self.generation += 1

    def release_probe(self, generation: int) -> None:

        if (
            generation == self.generation
            and self.state == CircuitState.HALF_OPEN
        ):

            self.state = CircuitState.OPEN

            self.opened_at = self.clock()

            self.generation += 1

    def reset(self) -> None:

        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.opened_at = 0.0
        self.generation += 1