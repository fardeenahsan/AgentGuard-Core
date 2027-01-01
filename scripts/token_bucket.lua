-- KEYS[1]: bucket key; ARGV[1]: capacity; ARGV[2]: refill rate
-- Single Redis GET/SET pair keeps the token-bucket decision atomic while
-- avoiding hash-field and separate expiry commands. Redis TIME is shared
-- across gateway instances. The v2 key prefix avoids collisions with the
-- previous hash-backed representation.
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local redis_time = redis.call("TIME")
local now = tonumber(redis_time[1]) + tonumber(redis_time[2]) / 1000000

local data = redis.call("GET", key)
local tokens = capacity
local last_updated = now
if data then
    local saved_tokens, saved_time = string.match(data, "^([^|]+)|([^|]+)$")
    if saved_tokens and saved_time then
        tokens = tonumber(saved_tokens) or capacity
        last_updated = tonumber(saved_time) or now
    end
end

local elapsed = math.max(0, now - last_updated)
tokens = math.min(capacity, tokens + elapsed * refill_rate)
local allowed = 0
if tokens >= 1 then
    tokens = tokens - 1
    allowed = 1
end

redis.call("SET", key, tostring(tokens) .. "|" .. tostring(now), "EX", 3600)
return {allowed, math.floor(tokens)}
