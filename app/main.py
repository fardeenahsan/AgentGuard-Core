from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis
from redis.exceptions import RedisError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.circuit_breaker import NativeCircuitBreaker
from app.config import DEFAULT_BUCKET_CAPACITY, DEFAULT_REFILL_RATE, REDIS_HOST, REDIS_PORT
from app.rate_limiter import RedisTokenBucket


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
        health_check_interval=30,
    )
    breaker = None
    try:
        await client.ping()
        app.state.redis = client
        app.state.rate_limiter = RedisTokenBucket(
            client, capacity=DEFAULT_BUCKET_CAPACITY, refill_rate=DEFAULT_REFILL_RATE
        )
        breaker = NativeCircuitBreaker()
        app.state.circuit_breaker = breaker
        yield
    finally:
        if breaker is not None:
            breaker.close()
        await client.aclose()


app = FastAPI(
    title="AgentGuard-Core Gateway",
    description="Rate-limiting and resilience gateway for AI-agent tool calls.",
    version="1.1.0",
    lifespan=lifespan,
)


class ToolCallRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    simulate_failure: bool = False


class AgentGuardTelemetryMiddleware:
    """Pure ASGI telemetry middleware; avoids BaseHTTPMiddleware task overhead."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        import time

        started = time.perf_counter()

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend([
                    (
                        b"x-agentguard-latency-ms",
                        f"{(time.perf_counter() - started) * 1000:.3f}".encode("ascii"),
                    ),
                    (b"x-agentguard-gateway", b"Active"),
                ])
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(AgentGuardTelemetryMiddleware)

@app.get("/health")
async def health(request: Request):
    client = getattr(request.app.state, "redis", None)
    if client is None:
        raise HTTPException(status_code=503, detail="Gateway is not ready")
    try:
        await client.ping()
    except RedisError:
        raise HTTPException(status_code=503, detail="Redis unavailable")
    return {"status": "healthy", "service": "AgentGuard-Core"}


async def get_rate_limiter(request: Request):
    return request.app.state.rate_limiter


def get_circuit_breaker(request: Request):
    return request.app.state.circuit_breaker


@app.post("/v1/execute")
async def execute_tool(
    req: ToolCallRequest,
    response: Response,
    limiter=Depends(get_rate_limiter),
    breaker=Depends(get_circuit_breaker),
):
    # Check the distributed limiter first: a rejected request must not reserve
    # the circuit breaker's single HALF_OPEN recovery probe.
    try:
        allowed, remaining = await limiter.check(req.agent_id, req.tool_name)
    except (RedisError, TimeoutError, OSError):
        raise HTTPException(
            status_code=503,
            detail="Rate-limiting service unavailable; request failed closed.",
            headers={"Retry-After": "1"},
        )

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail={
                "error": "rate_limit_exceeded",
                "agent_id": req.agent_id,
                "tool_name": req.tool_name,
            },
            headers={
                "X-AgentGuard-RateLimit-Remaining": str(remaining),
                "X-AgentGuard-Circuit-State": breaker.state_name,
            },
        )

    if not breaker.allow_request():
        raise HTTPException(
            status_code=503,
            detail="Circuit breaker is open; downstream execution is blocked.",
            headers={
                "X-AgentGuard-Circuit-State": "OPEN",
                "Retry-After": "10",
            },
        )

    if req.simulate_failure:
        breaker.record_failure()
        raise HTTPException(
            status_code=502,
            detail="Simulated downstream failure.",
            headers={"X-AgentGuard-Circuit-State": breaker.state_name},
        )

    breaker.record_success()
    response.headers["X-AgentGuard-Circuit-State"] = breaker.state_name
    response.headers["X-AgentGuard-RateLimit-Remaining"] = str(remaining)
    return {
        "status": "ALLOWED",
        "agent_id": req.agent_id,
        "tool_name": req.tool_name,
        "remaining_tokens": remaining,
        "message": "Tool call passed AgentGuard-Core checks.",
    }
