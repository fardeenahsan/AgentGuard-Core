# Architecture notes

This document describes the current implementation in the repository. It distinguishes implemented behavior from possible future extensions.

## Request path

```mermaid
sequenceDiagram
    participant C as Agent / Client
    participant F as FastAPI gateway
    participant R as Redis Lua token bucket
    participant B as Native C++ breaker
    participant T as Simulated tool path

    C->>F: POST /v1/execute
    F->>R: Atomic token-bucket check
    alt Bucket exhausted
        R-->>F: Denied
        F-->>C: 429 Too Many Requests
    else Token available
        R-->>F: Allowed + remaining tokens
        F->>B: allow_request()
        alt Circuit open
            B-->>F: Reject
            F-->>C: 503 Service Unavailable
        else Circuit permits request
            B-->>F: Permit
            F->>T: Simulate tool call
            alt Simulated failure
                T-->>F: Failure
                F->>B: record_failure()
                F-->>C: 502 Bad Gateway
            else Success
                T-->>F: Success
                F->>B: record_success()
                F-->>C: 200 OK
            end
        end
    end
```

## Component responsibilities

| Component | Responsibility | Current boundary |
|---|---|---|
| FastAPI (`app/main.py`) | Request validation, orchestration, health endpoint, response headers. | Tool execution is a simulated success/failure path. |
| Redis token bucket (`app/rate_limiter.py` and Lua script) | Atomically checks and updates per-agent/per-tool token state. | Shared Redis provides a common rate-limit decision across gateway processes. |
| Native breaker (`circuit_breaker.cpp`, `app/circuit_breaker.py`) | Tracks CLOSED, OPEN, and HALF_OPEN state and gates downstream calls. | State is process-local; each gateway process has its own breaker instance. |
| Docker Compose | Runs gateway and Redis on a private Compose network. | Single local deployment topology. |
| GitHub Actions | Builds native library, runs tests with Redis, then exercises live gateway behavior. | CI validation, not a production deployment pipeline. |

## Important invariants

1. **Rate limit before breaker reservation.** A rejected 429 request must not consume the circuit breaker's single HALF_OPEN probe.
2. **Fail closed on limiter outage.** If Redis cannot evaluate the token bucket, the gateway returns 503 rather than allowing an unchecked request.
3. **One recovery probe.** The native circuit breaker allows a single HALF_OPEN probe at a time.
4. **Explicit failure accounting.** The current demonstration path records simulated downstream failures and returns 502 to the caller.

## Design trade-offs

- **Redis Lua:** Keeping token comparison and state update in one script makes the bucket operation atomic without a read/modify/write race between gateway instances.
- **Native C++ breaker:** The breaker is implemented in C++ and called through `ctypes`; this demonstrates a native component boundary, but adds a compiled-library requirement to local development and deployment.
- **Process-local breaker state:** This keeps the prototype small and avoids introducing distributed coordination for breaker transitions. It also means breaker state is not consistent across replicas; a multi-replica deployment would need a shared coordination design or a deliberate per-instance policy.
- **Single worker benchmark choice:** The tested four-worker configuration was slower on the measured local machine. This is an environment-specific result, not a universal recommendation.

## Next engineering steps

These are future improvements, not implemented features:

- Replace the simulated tool path with a timeout-bounded downstream adapter interface.
- Add authentication and per-agent authorization before accepting tool calls.
- Decide whether circuit-breaker state should be shared or intentionally isolated per instance, then test multi-replica behavior.
- Add deployment-level load tests and publish environment details alongside benchmark results.
- Add structured metrics and tracing for production observability.
