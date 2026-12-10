"""Redis-backed rate limiting and semantic cache.

Security notes (the cache is a data-leak risk if done naively):
  * Entries are keyed by (knowledge-base epoch, sorted role set). An answer produced for one
    role set is never served to a different one.
  * The epoch (`kb:epoch`) is bumped whenever a document is uploaded, deleted, re-roled or
    finishes ingesting, which instantly orphans every older cached answer. A user whose access
    was just narrowed can therefore not read a stale cached answer.
  * Only the final PII-masked answer + citations are cached.
No settings import: thresholds are passed in, so this module is easy to test.
"""
import base64
import hashlib
import json
import logging
import time

import numpy as np

log = logging.getLogger(__name__)
EPOCH_KEY = "kb:epoch"


def roles_hash(roles) -> str:
    return hashlib.sha256(",".join(sorted(set(roles))).encode()).hexdigest()[:16]


async def get_epoch(redis) -> int:
    return int(await redis.get(EPOCH_KEY) or 0)


async def safe_bump_epoch(redis) -> None:
    try:
        await redis.incr(EPOCH_KEY)
    except Exception:  # noqa: BLE001
        log.warning("could not bump %s; cached answers may be stale until TTL", EPOCH_KEY)


class RateLimiter:
    """Fixed window per user per minute."""

    def __init__(self, redis, limit_per_minute: int):
        self.redis, self.limit = redis, limit_per_minute

    async def check(self, user_id: str) -> tuple[bool, int]:
        now = time.time()
        key = f"rl:{user_id}:{int(now // 60)}"
        n = await self.redis.incr(key)
        if n == 1:
            await self.redis.expire(key, 70)
        return n <= self.limit, max(1, 60 - int(now) % 60)


class SemanticCache:
    def __init__(self, redis, threshold: float, ttl_seconds: int, max_entries: int):
        self.redis, self.threshold, self.ttl, self.max_entries = redis, threshold, ttl_seconds, max_entries

    async def _key(self, roles) -> str:
        return f"sc:v2:{await get_epoch(self.redis)}:{roles_hash(roles)}"

    async def lookup(self, roles, embedding: list[float]) -> dict | None:
        raw = await self.redis.lrange(await self._key(roles), 0, -1)
        if not raw:
            return None
        q = np.asarray(embedding, dtype=np.float32)
        best, best_payload = -1.0, None
        for item in raw:
            entry = json.loads(item)
            vec = np.frombuffer(base64.b64decode(entry["e"]), dtype=np.float32)
            if vec.shape != q.shape:
                continue
            sim = float(vec @ q)           # embeddings are L2-normalised: dot = cosine
            if sim > best:
                best, best_payload = sim, entry["p"]
        return best_payload if best >= self.threshold else None

    async def store(self, roles, embedding: list[float], payload: dict) -> None:
        key = await self._key(roles)
        vec = base64.b64encode(np.asarray(embedding, dtype=np.float32).tobytes()).decode()
        await self.redis.lpush(key, json.dumps({"e": vec, "p": payload}))
        await self.redis.ltrim(key, 0, self.max_entries - 1)
        await self.redis.expire(key, self.ttl)
