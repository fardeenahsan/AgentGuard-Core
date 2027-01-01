# AgentGuard-Core

[![CI](https://github.com/fardeenahsan/AgentGuard-Core/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fardeenahsan/AgentGuard-Core/actions/workflows/ci.yml)

**A fault-tolerant gateway prototype for AI-agent tool calls.** AgentGuard combines asynchronous FastAPI request handling, an atomic Redis/Lua token-bucket rate limiter, and a native C++ circuit breaker to control request volume and contain simulated downstream failures.

> **Project status:** Core gateway, automated tests, and Redis-backed end-to-end smoke checks are implemented. Tool execution is currently simulated; this is not yet a production-ready agent execution platform.

## Implemented

- Per-agent, per-tool token buckets.
- Atomic Redis Lua decisions shared by gateway workers.
- Async Redis I/O in the FastAPI request path.
- Fail-closed behavior when Redis is unavailable (HTTP 503 rather than bypassing rate limits).
- Rate-limit checks run before reserving a circuit-breaker probe, so rejected requests cannot strand HALF_OPEN recovery.
- Native C++ circuit breaker called through Python `ctypes`.
- CLOSED, OPEN, and HALF_OPEN states, with one half-open probe at a time.
- Health endpoint and latency / circuit-state response headers.
- Pure ASGI telemetry middleware and disabled Uvicorn access logging to reduce per-request hot-path overhead.
- Multi-stage Docker build that compiles the C++ library and copies it into the runtime image.

Tool execution is currently simulated. This is a gateway/resilience prototype, not yet a real agent-framework or downstream-service integration.

## Architecture

```text
Agent / Client -> FastAPI async gateway
                    |-> C++ circuit breaker (ctypes)
                    |-> Async Redis -> atomic Lua token bucket
```

## Quick Start

Requirements: Git, Docker Desktop (Linux containers), and Docker Compose.

Clone the repository and start the gateway plus Redis:

```powershell
git clone https://github.com/fardeenahsan/AgentGuard-Core.git
cd AgentGuard-Core
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

Example request:

```powershell
$body = @{
  agent_id = "agent_alpha"
  tool_name = "database_query"
  payload = @{}
} | ConvertTo-Json
Invoke-RestMethod -Uri "http://localhost:8000/v1/execute" -Method Post -ContentType "application/json" -Body $body
```

Default bucket capacity is 5 requests and refill rate is 1 token/second. Exceeding the budget returns HTTP 429. Three consecutive simulated downstream failures open the circuit; an open circuit returns HTTP 503. Set `"simulate_failure": true` in the JSON body to exercise the demonstration failure path.

## Tests

Run the unit and native circuit-breaker tests:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The Python tests cover API behavior, Redis failure handling, rate-limit ordering, and the rate-limiter wrapper. The native C++ shared library is built in CI, and `tests/test_native_circuit_breaker.py` exercises CLOSED → OPEN → HALF_OPEN → CLOSED recovery plus failed-probe reopening against the real compiled library.

For an end-to-end check against the running Docker Compose stack, use a separate terminal:

```powershell
python scripts/smoke_test.py --url http://localhost:8000
```

The smoke test verifies the default five-token bucket returns five HTTP 200 responses followed by HTTP 429, then triggers three simulated downstream failures, verifies HTTP 503 while the circuit is OPEN, waits for the 10-second cooldown, and verifies a successful HALF_OPEN recovery probe. It takes approximately 11 seconds plus request time. Run it against a clean stack with default rate-limit settings; it deliberately uses unique agent IDs to avoid collisions with earlier tests. Runtime dependencies are separated from test-only dependencies.

## Benchmark

The benchmark sends concurrent POST requests to `/v1/execute` and reports throughput, mean latency, nearest-rank p50/p95/p99 latency, status counts, successful 2xx responses, non-2xx responses, and transport errors. HTTP 4xx responses (including 429) are not counted as successful throughput.

Measurements on the local Docker environment, each with 10,000 requests at concurrency 100 and an elevated token-bucket budget:

| Configuration | Throughput | Mean | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|
| Original hash-backed limiter, 1 worker | 118.32 RPS | 798.116 ms | 512.466 ms | 2,509.15 ms | 4,117.488 ms |
| Original limiter, 4 workers | 98.70 RPS | 961.263 ms | 568.524 ms | 3,186.611 ms | 5,859.6 ms |
| Compact string-backed limiter, 1 worker | 107.16 RPS | 883.927 ms | 588.924 ms | 2,709.516 ms | 4,353.646 ms |
| Latest hot-path build, 1 worker | **129.93 RPS** | **724.712 ms** | **479.497 ms** | **2,227.333 ms** | **3,580.285 ms** |

The latest hot-path build was measured at 10,000 requests and concurrency 100: 10,000 HTTP 200 responses, zero non-2xx responses, and zero transport errors. Compared with the earlier 118.32 RPS one-worker baseline, this run delivered 9.8% higher throughput, with p95 latency 11.2% lower. The latest run used the local Docker environment and an elevated token-bucket budget to measure gateway throughput rather than rate-limit rejection behavior. These results are environment-specific, are not production capacity guarantees, and should be reproduced with the benchmark script before being used as claims. The four-worker and compact string-backed variants performed worse than the original one-worker/hash-backed baseline on this machine, so the implementation retains the hash-backed Redis Lua limiter and one Uvicorn worker.

Run the benchmark from the repository root:

```powershell
$env:DEFAULT_BUCKET_CAPACITY="1000000"; $env:DEFAULT_REFILL_RATE="1000000"; docker compose up --build -d --force-recreate gateway; python scripts/benchmark.py --url http://localhost:8000 --requests 10000 --concurrency 100
```

Restore default rate-limit settings:

```powershell
Remove-Item Env:DEFAULT_BUCKET_CAPACITY -ErrorAction SilentlyContinue
Remove-Item Env:DEFAULT_REFILL_RATE -ErrorAction SilentlyContinue
docker compose down
docker compose up --build -d
```

## Configuration

| Variable | Default | Purpose |
|---|---:|---|
| `REDIS_HOST` | `localhost` | Redis hostname |
| `REDIS_PORT` | `6379` | Redis port |
| `DEFAULT_BUCKET_CAPACITY` | `5` | Maximum tokens per agent/tool |
| `DEFAULT_REFILL_RATE` | `1.0` | Tokens replenished per second |
| `CB_LIB_PATH` | `./libcircuit.so` | Native shared-library path |

## Current limitations

- Tool execution is simulated; authentication, authorization, and real downstream adapters are not implemented.
- Circuit-breaker state is local to each gateway process, not shared across replicas.
- Redis and the native library are required at application startup; protections are not silently bypassed if either is missing.
- Benchmark results must be collected on the target environment before being used as performance claims.

## License

MIT
