-- KEYS[1]: bucket key; ARGV[1]: capacity; ARGV[2]: refill rate
-- Use Redis server time so all gateway instances share one clock.
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local redis_time = redis.call("TIME")
local now = tonumber(redis_time[1]) + tonumber(redis_time[2]) / 1000000
local data = redis.call("HMGET", key, "tokens", "last_updated")
local tokens = tonumber(data[1])
local last_updated = tonumber(data[2])

if not tokens or not last_updated then
    tokens = capacity
    last_updated = now
end

local elapsed = math.max(0, now - last_updated)
tokens = math.min(capacity, tokens + elapsed * refill_rate)
local allowed = 0
if tokens >= 1 then
    tokens = tokens - 1
    allowed = 1
end

redis.call("HSET", key, "tokens", tokens, "last_updated", now)
redis.call("EXPIRE", key, 3600)
return {allowed, math.floor(tokens)}
