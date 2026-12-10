import math

from app.services.cache import RateLimiter, SemanticCache, roles_hash, safe_bump_epoch


class FakeRedis:
    def __init__(self):
        self.kv, self.lists, self.ttl = {}, {}, {}

    async def get(self, k): return self.kv.get(k)
    async def incr(self, k):
        self.kv[k] = int(self.kv.get(k, 0)) + 1
        return self.kv[k]
    async def expire(self, k, s): self.ttl[k] = s
    async def lpush(self, k, v): self.lists.setdefault(k, []).insert(0, v)
    async def rpush(self, k, v): self.lists.setdefault(k, []).append(v)
    async def delete(self, k):
        self.lists.pop(k, None); self.kv.pop(k, None)

    @staticmethod
    def _slice(lst, start, end):
        n = len(lst)
        s = start if start >= 0 else max(n + start, 0)
        e = end if end >= 0 else n + end
        return lst[s:e + 1]

    async def ltrim(self, k, start, end): self.lists[k] = self._slice(self.lists.get(k, []), start, end)
    async def lrange(self, k, start, end): return self._slice(self.lists.get(k, []), start, end)


def unit(angle_deg: float, dim: int = 8) -> list[float]:
    v = [0.0] * dim
    v[0], v[1] = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    return v


def make_cache(r, threshold=0.92):
    return SemanticCache(r, threshold=threshold, ttl_seconds=60, max_entries=5)


async def test_hit_above_threshold_miss_below():
    c = make_cache(FakeRedis())
    await c.store(["hr"], unit(0), {"answer": "A"})
    assert (await c.lookup(["hr"], unit(10)))["answer"] == "A"      # cos ~0.985
    assert await c.lookup(["hr"], unit(60)) is None                  # cos 0.5


async def test_cache_never_crosses_role_sets():
    c = make_cache(FakeRedis())
    await c.store(["hr"], unit(0), {"answer": "HR secret"})
    assert await c.lookup(["employee"], unit(0)) is None
    assert await c.lookup(["employee", "hr"], unit(0)) is None       # different set, different key
    assert (await c.lookup(["hr"], unit(0)))["answer"] == "HR secret"


async def test_role_order_does_not_matter():
    assert roles_hash(["hr", "employee"]) == roles_hash(["employee", "hr"])
    assert roles_hash(["hr"]) != roles_hash(["hr", "employee"])


async def test_epoch_bump_invalidates_every_cached_answer():
    r = FakeRedis()
    c = make_cache(r)
    await c.store(["employee"], unit(0), {"answer": "old"})
    assert await c.lookup(["employee"], unit(0)) is not None
    await safe_bump_epoch(r)                                         # a document changed
    assert await c.lookup(["employee"], unit(0)) is None


async def test_cache_is_capped():
    r = FakeRedis()
    c = make_cache(r)
    for i in range(9):
        await c.store(["hr"], unit(i * 9), {"answer": str(i)})
    assert all(len(v) <= 5 for v in r.lists.values())


async def test_rate_limiter_blocks_after_limit():
    rl = RateLimiter(FakeRedis(), limit_per_minute=3)
    results = [(await rl.check("u1"))[0] for _ in range(5)]
    assert results == [True, True, True, False, False]
    assert (await rl.check("u2"))[0] is True                         # per-user windows
