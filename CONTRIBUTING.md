# Contributing

Thanks for taking an interest in AgentGuard-Core. This repository is an engineering prototype; changes should preserve the documented safety and reliability behavior.

## Development setup

Requirements: Python 3.13 (CI target), a C++17 compiler, Redis 7, and Docker Compose.

1. Fork and clone the repository.
2. Create and activate a virtual environment.
3. Install development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

4. Build the native circuit-breaker library:

```bash
g++ -std=c++17 -O3 -fPIC -shared -pthread circuit_breaker.cpp -o libcircuit.so
```

5. Start Redis and the gateway, preferably through Docker Compose:

```bash
docker compose up --build -d
```

## Validation

Run the test suite:

```bash
python -m pytest -q
```

Run the Redis-backed end-to-end smoke test against a clean Compose stack with default rate-limit settings:

```bash
python scripts/smoke_test.py --url http://localhost:8000
```

The smoke test intentionally waits for the configured circuit-breaker cooldown.

## Pull requests

- Keep changes focused and explain the behavior being changed.
- Add or update tests for bug fixes and new behavior.
- Update README or architecture documentation when setup, configuration, API behavior, or design trade-offs change.
- Include benchmark environment and exact command when reporting performance results.
- Do not describe simulated tool execution as a real downstream integration.
- Ensure CI passes before requesting review.
