import httpx
import pytest

from backend.gateway.resilience.retry import RetryPolicy


def test_default_retry_configuration():

    policy = RetryPolicy()

    assert policy.max_retries == 2

    assert policy.base_delay == 0.2


def test_first_retry_delay():

    policy = RetryPolicy()

    delay = policy.calculate_delay(0)

    assert 0.1 <= delay <= 0.2


def test_second_retry_delay():

    policy = RetryPolicy()

    delay = policy.calculate_delay(1)

    assert 0.2 <= delay <= 0.4


def test_maximum_delay():

    policy = RetryPolicy()

    delay = policy.calculate_delay(10)

    assert delay <= 2.0


def test_timeout_is_retryable():

    policy = RetryPolicy()

    assert policy.is_retryable(
        TimeoutError()
    )


@pytest.mark.parametrize(
    "status_code",
    [429, 500, 502, 503, 504],
)
def test_retryable_http_errors(status_code):

    request = httpx.Request(
        "POST",
        "https://mock.example/chat",
    )

    response = httpx.Response(
        status_code,
        request=request,
    )

    error = httpx.HTTPStatusError(
        "Temporary failure",
        request=request,
        response=response,
    )

    assert RetryPolicy.is_retryable(error)


@pytest.mark.parametrize(
    "status_code",
    [400, 401, 403, 422],
)
def test_non_retryable_http_errors(status_code):

    request = httpx.Request(
        "POST",
        "https://mock.example/chat",
    )

    response = httpx.Response(
        status_code,
        request=request,
    )

    error = httpx.HTTPStatusError(
        "Client error",
        request=request,
        response=response,
    )

    assert not RetryPolicy.is_retryable(error)


def test_negative_retries_rejected():

    with pytest.raises(ValueError):

        RetryPolicy(max_retries=-1)