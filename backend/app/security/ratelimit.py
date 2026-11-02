"""Fixed-window rate limiting on Redis, with a database-backed fallback."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RateBucket

# redis-py sends everything after numkeys as KEYS then ARGV, so the window is ARGV[1].
# A bucket that has no TTL (written before that was fixed, or touched between commands)
# is re-armed here: without an expiry the counter never resets and the account is
# locked out of logging in for good.
_LUA_INCR = """
local hits = redis.call('INCR', KEYS[1])
if hits == 1 or redis.call('TTL', KEYS[1]) < 0 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {hits, redis.call('TTL', KEYS[1])}
"""


class RateLimiter:
    def __init__(self, redis_client, db: AsyncSession) -> None:
        self._redis = redis_client
        self._db = db

    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        try:
            hits, ttl = await self._redis.eval(  # type: ignore[attr-defined]
                _LUA_INCR, 1, f"rl:{key}", str(window_seconds)
            )
            ttl_left = int(ttl or 0)
            # A caller needs a wait it can act on, so never report "retry in 0 seconds"
            # for a rejection.
            return int(hits) <= limit, ttl_left if ttl_left > 0 else window_seconds
        except Exception:
            return await self._hit_db(key, limit, window_seconds)

    async def _hit_db(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = datetime.now(timezone.utc)
        await self._db.execute(delete(RateBucket).where(RateBucket.expires_at <= now))
        bucket = await self._db.scalar(select(RateBucket).where(RateBucket.bucket_key == key))
        if bucket is None:
            bucket = RateBucket(bucket_key=key, hits=1, expires_at=now + timedelta(seconds=window_seconds))
            self._db.add(bucket)
        else:
            bucket.hits += 1
        await self._db.commit()
        retry = max(int((bucket.expires_at - now).total_seconds()), 1)
        return bucket.hits <= limit, retry

    async def clear(self, key: str) -> None:
        try:
            await self._redis.delete(f"rl:{key}")
        except Exception:
            await self._db.execute(delete(RateBucket).where(RateBucket.bucket_key == key))
            await self._db.commit()
