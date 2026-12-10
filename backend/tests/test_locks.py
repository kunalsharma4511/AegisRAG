from app.ingestion.locks import acquire, release


class FakeRedis:
    def __init__(self):
        self.kv = {}

    async def set(self, k, v, nx=False, ex=None):
        if nx and k in self.kv:
            return None
        self.kv[k] = v.encode() if isinstance(v, str) else v   # real Redis returns bytes
        return True

    async def get(self, k): return self.kv.get(k)
    async def delete(self, k): self.kv.pop(k, None)


async def test_second_run_for_same_document_cannot_start():
    r = FakeRedis()
    assert await acquire(r, "doc1", "A") is True
    assert await acquire(r, "doc1", "B") is False
    assert await acquire(r, "doc2", "B") is True          # other documents are independent


async def test_only_the_owner_can_release():
    r = FakeRedis()
    await acquire(r, "doc1", "A")
    await release(r, "doc1", "B")                          # not the owner: no effect
    assert await acquire(r, "doc1", "C") is False
    await release(r, "doc1", "A")
    assert await acquire(r, "doc1", "C") is True
