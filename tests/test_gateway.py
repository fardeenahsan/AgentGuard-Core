from fastapi.testclient import TestClient
from redis.exceptions import RedisError

from app.main import app, get_circuit_breaker, get_rate_limiter


class FakeLimiter:
    def __init__(self, allowed=True, error=None):
        self.allowed = allowed
        self.error = error

    async def check(self, agent_id, tool_name):
        if self.error:
            raise self.error
        return self.allowed, 4 if self.allowed else 0


class FakeBreaker:
    def __init__(self, state="CLOSED"):
        self.state_name = state
        self.allow_calls = 0
        self.failures = 0
        self.successes = 0

    def allow_request(self):
        self.allow_calls += 1
        return self.state_name != "OPEN"

    def record_success(self):
        self.successes += 1

    def record_failure(self):
        self.failures += 1


def setup_client(limiter=None, breaker=None):
    limiter = limiter or FakeLimiter()
    breaker = breaker or FakeBreaker()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_circuit_breaker] = lambda: breaker
    return TestClient(app), limiter, breaker


def teardown_function():
    app.dependency_overrides.clear()


def test_execute_success_and_headers():
    client, _, breaker = setup_client()
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search", "payload": {}
    })
    assert response.status_code == 200
    assert response.json()["status"] == "ALLOWED"
    assert response.headers["x-agentguard-gateway"] == "Active"
    assert "x-agentguard-latency-ms" in response.headers
    assert response.headers["x-agentguard-circuit-state"] == "CLOSED"
    assert response.headers["x-agentguard-rateLimit-remaining".lower()] == "4"
    assert breaker.allow_calls == 1
    assert breaker.successes == 1


def test_rate_limit_rejection_does_not_consume_half_open_probe():
    breaker = FakeBreaker(state="HALF_OPEN")
    client, _, _ = setup_client(FakeLimiter(allowed=False), breaker)
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search"
    })
    assert response.status_code == 429
    assert response.headers["x-agentguard-circuit-state"] == "HALF_OPEN"
    assert breaker.allow_calls == 0


def test_redis_failure_fails_closed_before_breaker():
    breaker = FakeBreaker()
    client, _, _ = setup_client(FakeLimiter(error=RedisError("Redis unavailable")), breaker)
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search"
    })
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert breaker.allow_calls == 0


def test_simulated_downstream_failure():
    client, _, breaker = setup_client()
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search", "simulate_failure": True
    })
    assert response.status_code == 502
    assert response.headers["x-agentguard-circuit-state"] == "CLOSED"
    assert breaker.failures == 1


def test_open_circuit_fast_fails():
    client, _, breaker = setup_client(breaker=FakeBreaker(state="OPEN"))
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search"
    })
    assert response.status_code == 503
    assert response.headers["x-agentguard-circuit-state"] == "OPEN"
    assert response.headers["retry-after"] == "10"
