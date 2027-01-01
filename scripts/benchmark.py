"""Concurrent HTTP benchmark for a running AgentGuard gateway."""
import argparse
import asyncio
import json
import statistics
import time

import httpx


def percentile(values, pct):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))]


async def run(args):
    latencies, statuses = [], {}
    errors = 0
    lock = asyncio.Lock()
    started = time.perf_counter()
    limits = httpx.Limits(max_connections=args.concurrency,
                          max_keepalive_connections=args.concurrency)
    async with httpx.AsyncClient(base_url=args.url, timeout=args.timeout, limits=limits) as client:
        async def worker(worker_id, count):
            nonlocal errors
            local_latencies, local_statuses, local_errors = [], {}, 0
            for sequence in range(count):
                payload = {"agent_id": f"benchmark-agent-{worker_id}",
                           "tool_name": "benchmark-tool", "payload": {"sequence": sequence}}
                before = time.perf_counter()
                try:
                    response = await client.post("/v1/execute", json=payload)
                    local_statuses[response.status_code] = local_statuses.get(response.status_code, 0) + 1
                    if response.status_code >= 500:
                        local_errors += 1
                except httpx.HTTPError:
                    local_errors += 1
                local_latencies.append((time.perf_counter() - before) * 1000)
            async with lock:
                latencies.extend(local_latencies)
                for code, count_value in local_statuses.items():
                    statuses[code] = statuses.get(code, 0) + count_value
                errors += local_errors

        base, extra = divmod(args.requests, args.concurrency)
        await asyncio.gather(*(worker(i, base + (i < extra))
                               for i in range(args.concurrency) if base + (i < extra) > 0))
    duration = time.perf_counter() - started
    print(json.dumps({
        "url": args.url, "requests": len(latencies), "concurrency": args.concurrency,
        "duration_seconds": round(duration, 3),
        "throughput_requests_per_second": round(len(latencies) / duration, 2) if duration else 0,
        "latency_ms": {
            "mean": round(statistics.fmean(latencies), 3) if latencies else 0,
            "p50": round(percentile(latencies, 50), 3),
            "p95": round(percentile(latencies, 95), 3),
            "p99": round(percentile(latencies, 99), 3),
        },
        "status_counts": statuses, "transport_or_server_errors": errors,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--requests", type=int, default=10000)
    parser.add_argument("--concurrency", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("--requests and --concurrency must be positive")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
