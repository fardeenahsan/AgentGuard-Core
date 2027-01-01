import ctypes
import os
from pathlib import Path


class NativeCircuitBreaker:
    CLOSED, OPEN, HALF_OPEN = 0, 1, 2

    def __init__(self, library_path: str | None = None, name: str = "tool-service",
                 failure_threshold: int = 3, cooldown_seconds: int = 10):
        path = Path(library_path or os.getenv("CB_LIB_PATH", "./libcircuit.so"))
        self._handle = None
        self._lib = ctypes.CDLL(str(path.resolve()))
        self._lib.create_circuit_breaker.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        self._lib.create_circuit_breaker.restype = ctypes.c_void_p
        self._lib.cb_allow_request.argtypes = [ctypes.c_void_p]
        self._lib.cb_allow_request.restype = ctypes.c_bool
        self._lib.cb_record_success.argtypes = [ctypes.c_void_p]
        self._lib.cb_record_failure.argtypes = [ctypes.c_void_p]
        self._lib.cb_get_state.argtypes = [ctypes.c_void_p]
        self._lib.cb_get_state.restype = ctypes.c_int
        self._lib.destroy_circuit_breaker.argtypes = [ctypes.c_void_p]
        self._lib.destroy_circuit_breaker.restype = None
        self._handle = self._lib.create_circuit_breaker(
            name.encode("utf-8"), failure_threshold, cooldown_seconds
        )
        if not self._handle:
            raise RuntimeError("Could not create native circuit breaker")

    def allow_request(self) -> bool:
        return bool(self._lib.cb_allow_request(self._handle))

    def record_success(self) -> None:
        self._lib.cb_record_success(self._handle)

    def record_failure(self) -> None:
        self._lib.cb_record_failure(self._handle)

    @property
    def state(self) -> int:
        return int(self._lib.cb_get_state(self._handle))

    @property
    def state_name(self) -> str:
        return {0: "CLOSED", 1: "OPEN", 2: "HALF_OPEN"}.get(self.state, "UNKNOWN")

    def close(self) -> None:
        if getattr(self, "_handle", None):
            self._lib.destroy_circuit_breaker(self._handle)
            self._handle = None

    def __del__(self):
        self.close()
