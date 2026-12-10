"""Show what is really stored for each document, using the SAME Qdrant and Postgres the app uses
(settings come from backend/.env), so you never inspect the wrong database by accident.

    python -m scripts.inspect_docs                      # overview of every document
    python -m scripts.inspect_docs --find "512-34-6789" # which documents contain this text in their
                                                        # stored chunks (stored text is UNMASKED)
"""
import argparse
import asyncio
from collections import Counter

from qdrant_client import models as qm
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Document
from app.db.session import SessionLocal, engine
from app.services.qdrant_store import QdrantStore
from app.services.reconcile import find_orphans


async def scroll_all(store: QdrantStore, doc_id: str) -> list:
    flt = qm.Filter(must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))])
    points, offset = [], None
    while True:
        batch, offset = await store.client.scroll(
            collection_name=store.collection, scroll_filter=flt, limit=100, offset=offset,
            with_payload=["run_id", "content_sha", "text", "allowed_roles"], with_vectors=False,
        )
        points.extend(batch)
        if offset is None:
            return points


async def main(find: str | None) -> None:
    store = QdrantStore()
    host = settings.qdrant_url.split("://", 1)[-1].split("/")[0]
    print(f"Qdrant: {host}   collection: {store.collection}\n")
    async with SessionLocal() as db:
        docs = (await db.execute(select(Document).order_by(Document.filename))).scalars().all()

    for d in docs:
        points = await scroll_all(store, str(d.id))
        runs = Counter((p.payload.get("run_id"), p.payload.get("content_sha")) for p in points)
        roles = sorted({r for p in points for r in (p.payload.get("allowed_roles") or [])})
        print(f"{d.filename}  [{d.department}]  status={d.status.value}  registry_chunks={d.chunk_count}  "
              f"points_in_qdrant={len(points)}")
        print(f"    registry sha {d.sha256[:12]}  pii_tags=[{', '.join(d.pii_entity_types)}]  roles_on_points={roles}")
        for (run_id, sha), n in runs.items():
            tag = "matches registry" if sha == d.sha256 else "OLD VERSION (differs from registry)"
            print(f"    run {str(run_id)[:8]}: {n} point(s), sha {str(sha)[:12]}  -> {tag}")
        if d.error:
            print(f"    error: {d.error}")
        if find:
            hit = any(find in (p.payload.get("text") or "") for p in points)
            print(f"    contains {find!r}: {hit}")
        print()

    orphans, _ = await find_orphans(store)
    if orphans:
        print("ORPHAN points (document not in the registry, still searchable):")
        for doc_id, n in orphans.items():
            print(f"    doc_id={doc_id}: {n} point(s)")
        print("    remove with: python -m scripts.purge_orphans --delete")
    else:
        print("No orphan points.")

    await store.client.close()
    await engine.dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", help="text to look for in the stored (unmasked) chunks")
    asyncio.run(main(ap.parse_args().find))
