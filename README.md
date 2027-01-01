# AgentGuard-Core

AgentGuard-Core is a gateway prototype for AI-agent tool calls. It combines a Redis-backed token-bucket rate limiter with a native C++ circuit breaker behind a FastAPI HTTP endpoint.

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
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The Python tests cover API behavior, Redis failure handling, rate-limit ordering, and the rate-limiter wrapper. The native C++ test compiles and exercises the circuit breaker when `g++` is available; CI runs it on Ubuntu. Runtime dependencies are separated from test-only dependencies.

## Benchmark

The benchmark sends concurrent POST requests to `/v1/execute` and reports throughput, mean latency, nearest-rank p50/p95/p99 latency, status counts, successful 2xx responses, non-2xx responses, and transport errors. HTTP 4xx responses (including 429) are not counted as successful throughput.

Measurements on the local Docker environment, each with 10,000 requests at concurrency 100 and an elevated token-bucket budget:

| Configuration | Throughput | Mean | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|
| Original hash-backed limiter, 1 worker | 118.32 RPS | 798.116 ms | 512.466 ms | 2,509.15 ms | 4,117.488 ms |
| Original limiter, 4 workers | 98.70 RPS | 961.263 ms | 568.524 ms | 3,186.611 ms | 5,859.6 ms |
| Compact string-backed limiter, 1 worker | 107.16 RPS | 883.927 ms | 588.924 ms | 2,709.516 ms | 4,353.646 ms |

The four-worker and compact string-backed variants both performed worse than the original one-worker/hash-backed baseline on this machine. The implementation therefore retains the original hash-backed Redis Lua limiter and one Uvicorn worker. These are measurements from earlier code revisions on the local Docker environment, not measurements of the latest hot-path changes and not production capacity guarantees. Re-run the benchmark after rebuilding before comparing performance. Results depend on host CPU, Docker resource allocation, Redis, and workload.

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
