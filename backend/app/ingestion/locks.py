"""Per-document ingestion lock (Redis SET NX EX).

Two ingestion jobs for the same document must never run at once: each one finishes by deleting
"the other runs' points", so concurrent runs can delete each other's data and leave the document
with zero points while the registry says `ready`.
"""
LOCK_TTL_SECONDS = 1800   # == worker job_timeout, so a crashed worker cannot hold a lock forever


def _key(doc_id: str) -> str:
    return f"lock:ingest:{doc_id}"


async def acquire(redis, doc_id: str, token: str) -> bool:
    return bool(await redis.set(_key(doc_id), token, nx=True, ex=LOCK_TTL_SECONDS))


async def release(redis, doc_id: str, token: str) -> None:
    """Release only if we still own the lock (it may have expired and been taken by another run)."""
    current = await redis.get(_key(doc_id))
    if isinstance(current, bytes):
        current = current.decode()
    if current == token:
        await redis.delete(_key(doc_id))
