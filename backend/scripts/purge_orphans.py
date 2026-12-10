"""Find (and optionally delete) points in Qdrant that belong to no registered document.

    python -m scripts.purge_orphans             # dry run: list orphans
    python -m scripts.purge_orphans --delete    # delete them (also clears the answer cache)

Safety: refuses to delete when the registry is empty (that usually means the wrong database), unless --force.
"""
import argparse
import asyncio

from redis.asyncio import Redis

from app.core.config import settings
from app.db.session import engine
from app.services.cache import safe_bump_epoch
from app.services.qdrant_store import QdrantStore
from app.services.reconcile import find_orphans


async def main(delete: bool, force: bool) -> None:
    store = QdrantStore()
    host = settings.qdrant_url.split("://", 1)[-1].split("/")[0]
    print(f"Qdrant: {host}   collection: {store.collection}")
    orphans, registered = await find_orphans(store)
    print(f"Registered documents: {registered}")
    if not orphans:
        print("No orphan points.")
    else:
        for doc_id, n in orphans.items():
            print(f"  orphan doc_id={doc_id}: {n} point(s)")
        if not delete:
            print("\nDry run. Re-run with --delete to remove them.")
        elif registered == 0 and not force:
            print("\nRefusing to delete: the registry is empty (wrong database?). Use --force to override.")
        else:
            for doc_id in orphans:
                if doc_id == "None":
                    print("  skipping points without a doc_id (inspect them manually)")
                    continue
                await store.delete_by_doc_id(doc_id)
                print(f"  deleted {doc_id}")
            redis = Redis.from_url(settings.redis_url, decode_responses=True)
            await safe_bump_epoch(redis)          # cached answers may contain the removed text
            await redis.aclose()
            print("Done. Answer cache cleared.")
    await store.client.close()
    await engine.dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--delete", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.delete, a.force))
