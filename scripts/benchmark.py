"""Concurrent HTTP benchmark for a running AgentGuard gateway."""
import argparse
import asyncio
import json
import math
import statistics
import time

import httpx


def percentile(values, pct):
    """Return the nearest-rank percentile (1-based rank, rounded up)."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    rank = max(1, math.ceil((pct / 100) * len(ordered)))
    return ordered[min(len(ordered) - 1, rank - 1)]


async def run(args):
    latencies, statuses = [], {}
    transport_errors = 0
    non_2xx_responses = 0
    lock = asyncio.Lock()
    started = time.perf_counter()
    limits = httpx.Limits(
        max_connections=args.concurrency,
        max_keepalive_connections=args.concurrency,
    )

    async with httpx.AsyncClient(
        base_url=args.url, timeout=args.timeout, limits=limits
    ) as client:

        async def worker(worker_id, count):
            nonlocal transport_errors, non_2xx_responses
            local_latencies = []
            local_statuses = {}
            local_transport_errors = 0
            local_non_2xx = 0

            for sequence in range(count):
                payload = {
                    "agent_id": f"benchmark-agent-{worker_id}",
                    "tool_name": "benchmark-tool",
                    "payload": {"sequence": sequence},
                }
                before = time.perf_counter()
                try:
                    response = await client.post("/v1/execute", json=payload)
                    code = response.status_code
                    local_statuses[code] = local_statuses.get(code, 0) + 1
                    if not 200 <= code < 300:
                        local_non_2xx += 1
                except httpx.HTTPError:
                    local_transport_errors += 1
                local_latencies.append((time.perf_counter() - before) * 1000)

            async with lock:
                latencies.extend(local_latencies)
                for code, count_value in local_statuses.items():
                    statuses[code] = statuses.get(code, 0) + count_value
                transport_errors += local_transport_errors
                non_2xx_responses += local_non_2xx

        base, extra = divmod(args.requests, args.concurrency)
        await asyncio.gather(
            *(
                worker(i, base + (i < extra))
                for i in range(args.concurrency)
                if base + (i < extra) > 0
            )
        )

    duration = time.perf_counter() - started
    successful = sum(
        count for code, count in statuses.items() if 200 <= code < 300
    )
    print(
        json.dumps(
            {
                "url": args.url,
                "requests": len(latencies),
                "concurrency": args.concurrency,
                "duration_seconds": round(duration, 3),
                "throughput_requests_per_second": (
                    round(len(latencies) / duration, 2) if duration else 0
                ),
                "latency_ms": {
                    "mean": round(statistics.fmean(latencies), 3) if latencies else 0,
                    "p50": round(percentile(latencies, 50), 3),
                    "p95": round(percentile(latencies, 95), 3),
                    "p99": round(percentile(latencies, 99), 3),
                },
                "successful_responses": successful,
                "non_2xx_responses": non_2xx_responses,
                "transport_errors": transport_errors,
                "status_counts": statuses,
            },
            indent=2,
        )
    )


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
