import shutil
import subprocess
import time
from pathlib import Path

import pytest
from app.circuit_breaker import NativeCircuitBreaker


def test_native_breaker_trip_and_single_half_open_probe(tmp_path):
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("g++ is not installed")
    root = Path(__file__).resolve().parents[1]
    library = tmp_path / "libcircuit.so"
    subprocess.run([
        compiler, "-std=c++17", "-O2", "-fPIC", "-shared", "-pthread",
        str(root / "circuit_breaker.cpp"), "-o", str(library),
    ], check=True)
    breaker = NativeCircuitBreaker(str(library), failure_threshold=2, cooldown_seconds=1)
    try:
        breaker.record_failure()
        assert breaker.allow_request()
        breaker.record_failure()
        assert breaker.state == NativeCircuitBreaker.OPEN
        assert not breaker.allow_request()
        time.sleep(1.05)
        assert breaker.allow_request()
        assert breaker.state == NativeCircuitBreaker.HALF_OPEN
        assert not breaker.allow_request()
        breaker.record_success()
        assert breaker.state == NativeCircuitBreaker.CLOSED
        assert breaker.allow_request()
    finally:
        breaker.close()
