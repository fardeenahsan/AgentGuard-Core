import time
from pathlib import Path

from app.config import DEFAULT_BUCKET_CAPACITY, DEFAULT_REFILL_RATE

LUA_PATH = Path(__file__).resolve().parent.parent / "scripts" / "token_bucket.lua"
LUA_SCRIPT = LUA_PATH.read_text(encoding="utf-8")


class RedisTokenBucket:
    """Redis-backed token bucket; every decision is one atomic Lua execution."""

    def __init__(self, client, capacity=DEFAULT_BUCKET_CAPACITY, refill_rate=DEFAULT_REFILL_RATE):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        if refill_rate <= 0:
            raise ValueError("refill_rate must be greater than 0")
        self.client = client
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.script = client.register_script(LUA_SCRIPT)

    async def check(self, agent_id: str, tool_name: str) -> tuple[bool, int]:
        key = f"rate_limit:{agent_id}:{tool_name}"
        allowed, remaining = await self.script(
            keys=[key], args=[self.capacity, self.refill_rate, time.time()]
        )
        return bool(int(allowed)), int(remaining)
