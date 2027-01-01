from fastapi.testclient import TestClient
from app.main import app


class FakeLimiter:
    async def check(self, agent_id, tool_name):
        return True, 4


class FakeBreaker:
    def __init__(self):
        self.failures = 0
        self.state_name = "CLOSED"

    def allow_request(self):
        return self.state_name != "OPEN"

    def record_success(self):
        self.failures = 0
        if self.state_name == "HALF_OPEN":
            self.state_name = "CLOSED"

    def record_failure(self):
        self.failures += 1
        if self.failures >= 3:
            self.state_name = "OPEN"


def setup_client():
    app.state.rate_limiter = FakeLimiter()
    app.state.circuit_breaker = FakeBreaker()
    return TestClient(app)


def test_execute_success_and_headers():
    client = setup_client()
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search", "payload": {}
    })
    assert response.status_code == 200
    assert response.json()["status"] == "ALLOWED"
    assert response.headers["x-agentguard-gateway"] == "Active"
    assert "x-agentguard-latency-ms" in response.headers
    assert response.headers["x-agentguard-circuit-state"] == "CLOSED"


def test_rate_limit_rejection():
    class RejectingLimiter:
        async def check(self, agent_id, tool_name):
            return False, 0
    client = setup_client()
    app.state.rate_limiter = RejectingLimiter()
    response = client.post("/v1/execute", json={"agent_id": "agent-a", "tool_name": "search"})
    assert response.status_code == 429
    assert response.headers["x-agentguard-circuit-state"] == "CLOSED"


def test_simulated_downstream_failure():
    client = setup_client()
    response = client.post("/v1/execute", json={
        "agent_id": "agent-a", "tool_name": "search", "simulate_failure": True
    })
    assert response.status_code == 502
    assert response.headers["x-agentguard-circuit-state"] == "CLOSED"


def test_open_circuit_fast_fails():
    client = setup_client()
    app.state.circuit_breaker.state_name = "OPEN"
    response = client.post("/v1/execute", json={"agent_id": "agent-a", "tool_name": "search"})
    assert response.status_code == 503
    assert response.headers["x-agentguard-circuit-state"] == "OPEN"
