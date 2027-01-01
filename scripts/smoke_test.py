"""End-to-end checks against a running local AgentGuard Docker Compose stack.

Run with the gateway's default rate-limit settings:
    python scripts/smoke_test.py --url http://localhost:8000
The circuit-breaker recovery check waits for the configured 10-second cooldown.
"""
import argparse
import asyncio
import uuid

import httpx


async def main(url: str) -> None:
    run_id = uuid.uuid4().hex[:12]
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(base_url=url, timeout=timeout) as client:
        health = await client.get("/health")
        assert health.status_code == 200, f"health check failed: {health.status_code}"

        # The default bucket allows five requests, then rejects the sixth.
        rate_agent = f"smoke-rate-{run_id}"
        statuses = []
        for _ in range(6):
            response = await client.post(
                "/v1/execute",
                json={"agent_id": rate_agent, "tool_name": "smoke"},
            )
            statuses.append(response.status_code)
        assert statuses == [200, 200, 200, 200, 200, 429], (
            f"unexpected rate-limit sequence: {statuses}"
        )
        print("PASS: token bucket allows five calls and rejects the sixth with HTTP 429")

        # Use a fresh bucket for the breaker flow: three simulated failures open it.
        breaker_agent = f"smoke-breaker-{run_id}"
        for attempt in range(3):
            response = await client.post(
                "/v1/execute",
                json={
                    "agent_id": breaker_agent,
                    "tool_name": "smoke",
                    "simulate_failure": True,
                },
            )
            assert response.status_code == 502, (
                f"failure {attempt + 1} returned {response.status_code}"
            )

        opened = await client.post(
            "/v1/execute",
            json={"agent_id": breaker_agent, "tool_name": "smoke"},
        )
        assert opened.status_code == 503, (
            f"expected open circuit HTTP 503, got {opened.status_code}"
        )
        assert opened.headers.get("x-agentguard-circuit-state") == "OPEN"
        print("PASS: three simulated downstream failures open the circuit (HTTP 503)")

        print("Waiting 11 seconds for the configured 10-second circuit cooldown...")
        await asyncio.sleep(11)
        recovered = await client.post(
            "/v1/execute",
            json={"agent_id": breaker_agent, "tool_name": "smoke"},
        )
        assert recovered.status_code == 200, (
            f"HALF_OPEN recovery probe failed: HTTP {recovered.status_code}"
        )
        assert recovered.headers.get("x-agentguard-circuit-state") == "CLOSED"
        print("PASS: successful HALF_OPEN probe closes the circuit again")
        print("All AgentGuard end-to-end smoke checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    args = parser.parse_args()
    asyncio.run(main(args.url))
