"""Startup consistency check: every document the registry calls `ready` must still have its points
in Qdrant. If Qdrant was reset or lost data, flag those documents as failed so they show up and can
be re-indexed (POST /documents/{id}/reindex) instead of silently returning nothing."""
import logging
from collections import Counter

from sqlalchemy import select

from app.db.models import AuditLog, Document, DocumentStatus
from app.db.session import SessionLocal
from app.services.qdrant_store import QdrantStore

log = logging.getLogger(__name__)


async def reconcile_registry(store: QdrantStore) -> int:
    flagged = 0
    async with SessionLocal() as db:
        ready = (await db.execute(
            select(Document).where(Document.status == DocumentStatus.READY)
        )).scalars().all()
        for doc in ready:
            found = await store.count_by_doc_id(str(doc.id))
            expected = doc.chunk_count or 1
            if found < expected:
                doc.status = DocumentStatus.FAILED
                doc.error = f"Vector data missing ({found} of {expected} chunks found); re-index required"
                db.add(AuditLog(action="document_vectors_missing", resource_type="document",
                                resource_id=str(doc.id), detail={"found": found, "expected": expected}))
                flagged += 1
        if flagged:
            await db.commit()
    if flagged:
        log.warning("registry reconcile: %d document(s) flagged for re-index", flagged)
    return flagged


async def find_orphans(store: QdrantStore, max_points: int = 200_000) -> tuple[dict[str, int], int]:
    """Points in Qdrant whose doc_id is NOT in the registry (e.g. left behind after a reset or a
    delete that hit another Qdrant). They stay searchable, so they are a data-leak risk.
    Returns ({doc_id: point_count}, number_of_registered_documents)."""
    async with SessionLocal() as db:
        known = {str(i) for i in (await db.execute(select(Document.id))).scalars().all()}
    orphans: Counter = Counter()
    offset, seen = None, 0
    while True:
        batch, offset = await store.client.scroll(
            collection_name=store.collection, limit=1000, offset=offset,
            with_payload=["doc_id"], with_vectors=False,
        )
        for p in batch:
            doc_id = (p.payload or {}).get("doc_id")
            if doc_id not in known:
                orphans[str(doc_id)] += 1
        seen += len(batch)
        if offset is None or seen >= max_points:
            break
    return dict(orphans), len(known)
