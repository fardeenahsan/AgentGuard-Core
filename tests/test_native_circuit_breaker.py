import time
from pathlib import Path

import pytest

from app.circuit_breaker import NativeCircuitBreaker


LIBRARY = Path(__file__).resolve().parents[1] / "libcircuit.so"


@pytest.fixture
def breaker():
    if not LIBRARY.exists():
        pytest.skip("Build libcircuit.so before running native circuit-breaker tests")
    instance = NativeCircuitBreaker(
        library_path=str(LIBRARY),
        name="pytest-native-breaker",
        failure_threshold=2,
        cooldown_seconds=1,
    )
    try:
        yield instance
    finally:
        instance.close()


def test_native_breaker_opens_and_recovers_after_successful_probe(breaker):
    assert breaker.state_name == "CLOSED"
    assert breaker.allow_request()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state_name == "OPEN"
    assert not breaker.allow_request()

    time.sleep(1.05)
    assert breaker.allow_request()
    assert breaker.state_name == "HALF_OPEN"
    assert not breaker.allow_request(), "only one HALF_OPEN probe may be in flight"

    breaker.record_success()
    assert breaker.state_name == "CLOSED"
    assert breaker.allow_request()


def test_failed_half_open_probe_reopens_breaker(breaker):
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state_name == "OPEN"

    time.sleep(1.05)
    assert breaker.allow_request()
    assert breaker.state_name == "HALF_OPEN"
    breaker.record_failure()
    assert breaker.state_name == "OPEN"
    assert not breaker.allow_request()
