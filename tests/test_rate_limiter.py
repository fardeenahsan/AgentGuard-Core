import asyncio

from app.rate_limiter import RedisTokenBucket


class FakeRedis:
    def __init__(self):
        self.keys = None
        self.args = None

    def register_script(self, source):
        assert 'redis.call("GET"' in source
        assert 'redis.call("SET"' in source
        assert 'redis.call("TIME")' in source
        assert '"EX", 3600' in source

        async def execute(*, keys, args):
            self.keys, self.args = keys, args
            return [1, 3]

        return execute


def test_rate_limiter_calls_atomic_script():
    client = FakeRedis()
    limiter = RedisTokenBucket(client, capacity=4, refill_rate=2.0)
    allowed, remaining = asyncio.run(limiter.check("agent-1", "tool-a"))
    assert allowed is True and remaining == 3
    assert client.keys == ["rate_limit:v2:agent-1:tool-a"]
    assert client.args == [4, 2.0]
