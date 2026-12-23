import pytest

from backend.gateway.resilience.circuit_breaker import (
    CircuitBreaker,
    CircuitState,
)


def test_initial_state_closed():

    breaker = CircuitBreaker()

    assert breaker.state == CircuitState.CLOSED

    assert breaker.failure_count == 0

    assert breaker.acquire() is not None


def test_single_failure_keeps_circuit_closed():

    breaker = CircuitBreaker()

    generation = breaker.acquire()

    breaker.record_failure(generation)

    assert breaker.failure_count == 1

    assert breaker.state == CircuitState.CLOSED


def test_three_failures_open_circuit():

    breaker = CircuitBreaker()

    for _ in range(3):

        generation = breaker.acquire()

        breaker.record_failure(generation)

    assert breaker.state == CircuitState.OPEN

    assert breaker.failure_count == 3


def test_open_circuit_rejects_requests():

    breaker = CircuitBreaker(
        failure_threshold=1,
    )

    generation = breaker.acquire()

    breaker.record_failure(generation)

    assert breaker.acquire() is None


def test_success_resets_failures():

    breaker = CircuitBreaker()

    generation = breaker.acquire()

    breaker.record_failure(generation)

    generation = breaker.acquire()

    breaker.record_success(generation)

    assert breaker.failure_count == 0

    assert breaker.state == CircuitState.CLOSED


def test_half_open_after_timeout():

    current_time = [100.0]

    breaker = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=30,
        clock=lambda: current_time[0],
    )

    generation = breaker.acquire()

    breaker.record_failure(generation)

    current_time[0] += 31

    assert breaker.acquire() is not None

    assert breaker.state == CircuitState.HALF_OPEN


def test_only_one_probe_allowed():

    current_time = [100.0]

    breaker = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=30,
        clock=lambda: current_time[0],
    )

    breaker.record_failure(breaker.acquire())

    current_time[0] += 31

    first_probe = breaker.acquire()

    second_probe = breaker.acquire()

    assert first_probe is not None

    assert second_probe is None


def test_successful_probe_closes_circuit():

    current_time = [100.0]

    breaker = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=30,
        clock=lambda: current_time[0],
    )

    breaker.record_failure(breaker.acquire())

    current_time[0] += 31

    probe = breaker.acquire()

    breaker.record_success(probe)

    assert breaker.state == CircuitState.CLOSED

    assert breaker.failure_count == 0


def test_failed_probe_reopens_circuit():

    current_time = [100.0]

    breaker = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=30,
        clock=lambda: current_time[0],
    )

    breaker.record_failure(breaker.acquire())

    current_time[0] += 31

    probe = breaker.acquire()

    breaker.record_failure(probe)

    assert breaker.state == CircuitState.OPEN

    assert breaker.acquire() is None


def test_stale_success_is_ignored():

    breaker = CircuitBreaker(
        failure_threshold=1,
    )

    first_request = breaker.acquire()

    second_request = breaker.acquire()

    breaker.record_failure(second_request)

    breaker.record_success(first_request)

    assert breaker.state == CircuitState.OPEN


def test_cancelled_probe_releases_circuit():

    current_time = [100.0]

    breaker = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=30,
        clock=lambda: current_time[0],
    )

    breaker.record_failure(breaker.acquire())

    current_time[0] += 31

    probe = breaker.acquire()

    breaker.release_probe(probe)

    assert breaker.state == CircuitState.OPEN


def test_invalid_threshold_rejected():

    with pytest.raises(ValueError):

        CircuitBreaker(failure_threshold=0)