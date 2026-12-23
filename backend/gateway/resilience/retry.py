import random

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class RetryPolicy:

    max_retries: int = 2

    base_delay: float = 0.2

    max_delay: float = 2.0

    attempt_timeout: float = 10.0

    total_timeout: float = 30.0

    def __post_init__(self):

        if self.max_retries < 0:
            raise ValueError(
                "Retries cannot be negative"
            )

        if (
            self.base_delay <= 0
            or self.max_delay < self.base_delay
        ):
            raise ValueError(
                "Invalid retry delay configuration"
            )

        if (
            self.attempt_timeout <= 0
            or self.total_timeout <= 0
        ):
            raise ValueError(
                "Timeouts must be positive"
            )

    def calculate_delay(
        self,
        retry_number: int,
    ) -> float:

        if retry_number < 0:
            raise ValueError(
                "Retry number cannot be negative"
            )

        delay = min(
            self.base_delay * (2 ** retry_number),
            self.max_delay,
        )

        # Equal jitter
        return random.uniform(
            delay / 2,
            delay,
        )

    @staticmethod
    def is_retryable(
        error: Exception,
    ) -> bool:

        if isinstance(
            error,
            (TimeoutError, httpx.TransportError),
        ):
            return True

        if isinstance(error, httpx.HTTPStatusError):

            status_code = error.response.status_code

            return (
                status_code == 429
                or 500 <= status_code <= 599
            )

        return False


retry_policy = RetryPolicy()