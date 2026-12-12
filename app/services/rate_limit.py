"""Per-tenant rate limit: a token bucket stored in Redis.

Picture a bucket that holds `requests_per_minute` tokens and refills steadily
(requests_per_minute / 60 per second). Each request takes one token; an empty
bucket means 429. Bursts up to the bucket size are fine, the average is capped.
"""

import logging
import math
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, cast

import redis.asyncio as redis

from app.core.config import settings

logger = logging.getLogger(__name__)

# Runs inside Redis, so read-refill-take is one atomic step even with many API servers.
# Uses Redis' own clock (TIME) so servers with skewed clocks agree.
_TOKEN_BUCKET = """
local capacity = tonumber(ARGV[1])
local per_ms = tonumber(ARGV[2])
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local state = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(state[1]) or capacity
local ts = tonumber(state[2]) or now
tokens = math.min(capacity, tokens + (now - ts) * per_ms)
local wait_ms = 0
local allowed = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  wait_ms = math.ceil((1 - tokens) / per_ms)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', now)
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity / per_ms) + 1000)
return {allowed, wait_ms}
"""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    retry_after_s: int = 0


class RateLimiter:
    def __init__(self, url: str) -> None:
        self._redis = redis.from_url(url)
        self._script = self._redis.register_script(_TOKEN_BUCKET)

    async def hit(self, tenant_id: uuid.UUID, per_minute: int) -> RateLimitResult:
        try:
            reply = self._script(
                keys=[f"ratelimit:{tenant_id}"], args=[per_minute, per_minute / 60_000]
            )
            allowed, wait_ms = await cast(Any, reply)
        except redis.RedisError:
            # Fail open: a Redis outage shouldn't take the whole API down with it.
            logger.warning("Rate limiter unavailable, allowing request", exc_info=True)
            return RateLimitResult(allowed=True)
        return RateLimitResult(bool(allowed), math.ceil(int(wait_ms) / 1000))

    async def aclose(self) -> None:
        await self._redis.aclose()


@lru_cache
def get_rate_limiter() -> RateLimiter:
    return RateLimiter(settings.redis_url)
