# AgentGuard-Core

AgentGuard-Core is a gateway prototype for AI-agent tool calls. It combines a Redis-backed token-bucket rate limiter with a native C++ circuit breaker behind a FastAPI HTTP endpoint.

## Implemented

- Per-agent, per-tool token buckets.
- Atomic Redis Lua decisions shared by gateway workers.
- Async Redis I/O in the FastAPI request path.
- Native C++ circuit breaker called through Python `ctypes`.
- CLOSED, OPEN, and HALF_OPEN states, with one half-open probe at a time.
- Health endpoint and latency / circuit-state response headers.
- Multi-stage Docker build that compiles the C++ library and copies it into the runtime image.

Tool execution is currently simulated. This is a gateway/resilience prototype, not yet a real agent-framework or downstream-service integration.

## Architecture

```text
Agent / Client -> FastAPI async gateway
                    |-> C++ circuit breaker (ctypes)
                    |-> Async Redis -> atomic Lua token bucket
```

## Run with Docker Compose

Requirements: Docker Desktop with its Linux container engine running.

```powershell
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

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
```

The Python tests cover the API paths and rate-limiter wrapper. The native C++ test compiles and exercises the circuit breaker when `g++` is available; CI runs it on Ubuntu.

## Benchmark

The benchmark sends concurrent POST requests to `/v1/execute` and reports throughput, mean latency, p50/p95/p99 latency, status counts, and transport/server errors.

The Redis token bucket uses one atomic Lua script with Redis server time and a compact string-backed state. The v2 key namespace avoids collisions with keys created by the previous hash-backed script. Each decision uses one Redis GET and one SET-with-expiry instead of separate hash reads, hash writes, and expiry commands.

Local baseline measurements (10,000 requests, concurrency 100, elevated bucket budget):

| Configuration | Throughput | Mean | p50 | p95 | p99 | HTTP 200 |
|---|---:|---:|---:|---:|---:|---:|
| 1 Uvicorn worker, original hash script | 118.32 RPS | 798.116 ms | 512.466 ms | 2,509.15 ms | 4,117.488 ms | 10,000 |
| 4 Uvicorn workers, original hash script | 98.70 RPS | 961.263 ms | 568.524 ms | 3,186.611 ms | 5,859.6 ms | 10,000 |

The four-worker run performed worse on this local machine, so the Dockerfile retains one worker. The compact Redis script is a subsequent optimization and must be measured independently; no performance improvement is claimed until the next benchmark completes. Results depend on host CPU, Docker resource allocation, Redis, and workload.

Run from the repository root:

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
