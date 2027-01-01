# AgentGuard-Core

[![CI](https://github.com/fardeenahsan/AgentGuard-Core/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fardeenahsan/AgentGuard-Core/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) [![Python](https://img.shields.io/badge/Python-3.13%2B-blue)](https://www.python.org/) [![C++](https://img.shields.io/badge/C%2B%2B-17-blue)](https://isocpp.org/)

**A fault-tolerant gateway prototype for AI-agent tool calls.** AgentGuard combines asynchronous FastAPI request handling, an atomic Redis/Lua token-bucket rate limiter, and a native C++ circuit breaker to control request volume and contain downstream failures.

> **Status:** The gateway, automated tests, and Redis-backed end-to-end smoke checks are implemented. The current tool execution path is deliberately simulated; this repository is an engineering prototype, not a production-ready agent execution platform.

## Why this project

Agent-facing tools can be overwhelmed by repeated calls or continue receiving traffic while a dependency is failing. AgentGuard explores two complementary controls: distributed rate limiting to bound request volume, and a circuit breaker to stop sending calls into a failing downstream path and allow a controlled recovery probe.

## Key capabilities

- **Atomic rate limiting:** per-agent, per-tool token buckets evaluated by a Redis Lua script.
- **Async request path:** FastAPI with asynchronous Redis I/O.
- **Fail-closed behavior:** Redis failures return HTTP 503 instead of silently bypassing rate limits.
- **Native circuit breaker:** C++17 implementation exposed to Python through `ctypes`, with CLOSED, OPEN, and HALF_OPEN states.
- **Controlled recovery:** one HALF_OPEN probe at a time; rate-limit rejection happens before a recovery probe is reserved.
- **Operational visibility:** health endpoint, circuit-state and rate-limit headers, and request-latency telemetry.
- **Reproducible local stack:** Docker Compose starts the gateway and Redis; CI builds the native library and runs integration smoke checks.

## Architecture

```mermaid
flowchart LR
    Client["Agent / Client"] --> API["FastAPI async gateway"]
    API --> Limit{"Redis Lua token bucket"}
    Limit -->|"Denied"| Rate429["HTTP 429"]
    Limit -->|"Allowed"| CB{"Native C++ circuit breaker"}
    CB -->|"Open"| Circuit503["HTTP 503"]
    CB -->|"Closed / probe allowed"| Execute["Simulated tool execution"]
    Execute -->|"Success"| OK["HTTP 200"]
    Execute -->|"Failure"| Fail["HTTP 502 + record failure"]
    Fail --> CB
    OK --> CB
```

The Redis Lua script makes each token-bucket decision atomic across gateway processes. The circuit-breaker state is currently held in the gateway process; it is **not** shared across multiple replicas. See [Architecture notes](docs/ARCHITECTURE.md) for request flow and design trade-offs.

## Quick start

**Prerequisites:** Git, Docker Desktop (Linux containers), and Docker Compose.

```powershell
git clone https://github.com/fardeenahsan/AgentGuard-Core.git
cd AgentGuard-Core
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

### Send a request

```powershell
$body = @{
  agent_id = "agent_alpha"
  tool_name = "database_query"
  payload = @{}
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://localhost:8000/v1/execute" -Method Post -ContentType "application/json" -Body $body
```

The default bucket allows 5 requests and refills at 1 token per second. Exceeding the budget returns HTTP 429. Three consecutive simulated downstream failures open the circuit; while open, calls are rejected with HTTP 503. Set `"simulate_failure": true` in the request body to exercise this demonstration path.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Checks gateway readiness and Redis connectivity. |
| `POST` | `/v1/execute` | Applies rate limiting and circuit-breaker checks before the simulated tool-call path. |

Interactive API documentation is available at [http://localhost:8000/docs](http://localhost:8000/docs) after starting the stack.

## Verification

### Unit and native tests

Install development dependencies:

```powershell
python -m pip install -r requirements-dev.txt
```

Build the native C++ library locally (requires a C++17 compiler such as g++) and run the tests:

```powershell
g++ -std=c++17 -O3 -fPIC -shared -pthread circuit_breaker.cpp -o libcircuit.so
python -m pytest -q
```

The suite covers API behavior, Redis failure handling, rate-limit ordering, the rate-limiter wrapper, and native circuit-breaker state transitions. GitHub Actions performs the native build, runs the test suite against Redis 7, starts the gateway, and runs the live smoke test.

### Redis-backed end-to-end smoke test

With the Docker Compose stack running using the default rate-limit settings:

```powershell
python scripts/smoke_test.py --url http://localhost:8000
```

This verifies five allowed calls followed by HTTP 429, three simulated downstream failures, HTTP 503 while the circuit is OPEN, and successful HALF_OPEN recovery after the 10-second cooldown. It takes approximately 11 seconds plus request time and uses unique agent IDs.

## Benchmark

The benchmark sends concurrent POST requests to `/v1/execute` and reports throughput, mean latency, nearest-rank p50/p95/p99 latency, status counts, successful 2xx responses, non-2xx responses, and transport errors. HTTP 4xx responses (including 429) are not counted as successful throughput.

Measurements on the local Docker environment, each with 10,000 requests at concurrency 100 and an elevated token-bucket budget:

| Configuration | Throughput | Mean | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|
| Original hash-backed limiter, 1 worker | 118.32 RPS | 798.116 ms | 512.466 ms | 2,509.15 ms | 4,117.488 ms |
| Original limiter, 4 workers | 98.70 RPS | 961.263 ms | 568.524 ms | 3,186.611 ms | 5,859.6 ms |
| Compact string-backed limiter, 1 worker | 107.16 RPS | 883.927 ms | 588.924 ms | 2,709.516 ms | 4,353.646 ms |
| Latest hot-path build, 1 worker | **129.93 RPS** | **724.712 ms** | **479.497 ms** | **2,227.333 ms** | **3,580.285 ms** |

The latest hot-path build returned 10,000 HTTP 200 responses, zero non-2xx responses, and zero transport errors. Compared with the earlier 118.32 RPS one-worker baseline, this run delivered 9.8% higher throughput, with p95 latency 11.2% lower. This was measured locally in Docker with an elevated token-bucket budget to measure gateway throughput rather than rate-limit rejection behavior. Results are environment-specific, are not production capacity guarantees, and should be reproduced before being used as performance claims. The four-worker and compact string-backed variants performed worse than the original one-worker/hash-backed baseline on this machine, so the implementation retains the hash-backed Redis Lua limiter and one Uvicorn worker.

Run the benchmark from the repository root:

```powershell
$env:DEFAULT_BUCKET_CAPACITY="1000000"; $env:DEFAULT_REFILL_RATE="1000000"; docker compose up --build -d --force-recreate gateway; python scripts/benchmark.py --url http://localhost:8000 --requests 10000 --concurrency 100
```

Restore defaults:

```powershell
Remove-Item Env:DEFAULT_BUCKET_CAPACITY -ErrorAction SilentlyContinue
Remove-Item Env:DEFAULT_REFILL_RATE -ErrorAction SilentlyContinue
docker compose down
docker compose up --build -d
```

## Configuration

| Variable | Default | Purpose |
|---|---:|---|
| `REDIS_HOST` | `localhost` | Redis hostname (set to `redis` in Compose). |
| `REDIS_PORT` | `6379` | Redis port. |
| `DEFAULT_BUCKET_CAPACITY` | `5` | Maximum tokens per agent/tool. |
| `DEFAULT_REFILL_RATE` | `1.0` | Tokens replenished per second. |
| `CB_LIB_PATH` | `./libcircuit.so` | Native shared-library path (Compose uses `/usr/local/lib/libcircuit.so`). |

## Repository map

```text
app/                         FastAPI app, configuration, Redis limiter, C++ bridge
scripts/                     Benchmark and live end-to-end smoke test
tests/                       API, rate-limiter, benchmark, and native breaker tests
.github/workflows/ci.yml     Redis-backed CI pipeline
circuit_breaker.cpp          Native C++ circuit-breaker implementation
Dockerfile                   Multi-stage native build and gateway image
docker-compose.yml           Local gateway + Redis stack
docs/ARCHITECTURE.md         Detailed design and request flow
```

## Known limitations

- Tool execution is simulated; authentication, authorization, and real downstream adapters are not implemented.
- Circuit-breaker state is local to each gateway process, not shared across replicas.
- Redis and the native library are required at application startup; protections are not silently bypassed if either is missing.
- Benchmark results must be collected on the target environment before being used as performance claims.

## Contributing and security

- See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, test commands, and pull-request expectations.
- See [SECURITY.md](SECURITY.md) for responsible vulnerability reporting.

## License

MIT — see [LICENSE](LICENSE).
