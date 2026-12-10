"""Ingestion job: parse -> chunk -> PII-tag -> embed -> sync Qdrant + Supabase.

Consistency rules (the registry in Postgres is the source of truth):
  * Every run stamps its points with a fresh `run_id`. New points are written BEFORE the previous
    version's points are removed, so a re-ingest never leaves a search gap.
  * Roles are re-read from Postgres right before writing, and re-checked afterwards, so a role
    change or delete that races with ingestion is corrected instead of lost.
  * If the registry row was deleted or replaced by a newer upload meanwhile, this run rolls back
    its own points.
"""
import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from arq import Retry
from qdrant_client import models as qm

from app.core.config import settings
from app.db.models import AuditLog, Document, DocumentStatus
from app.db.session import SessionLocal
from app.guardrails.presidio_service import PresidioService
from app.ingestion.chunker import Chunk, chunk_pages
from app.ingestion.files import TABULAR_EXTENSIONS, sha256_file
from app.ingestion.locks import acquire, release
from app.ingestion.parsers.docling_parser import parse_with_docling
from app.ingestion.parsers.tabular_parser import parse_tabular
from app.services.embeddings import Embedder
from app.services.qdrant_store import DENSE_VECTOR, SPARSE_VECTOR, QdrantStore

log = logging.getLogger(__name__)


class IngestError(Exception):
    pass


@dataclass
class IngestServices:
    store: QdrantStore
    embedder: Embedder
    scanner: PresidioService


@dataclass
class ParsedDocument:
    chunks: list[Chunk]
    page_count: int


def parse_file(path: Path, ext: str, services: IngestServices) -> ParsedDocument:
    """Blocking. Route by type: Pandas for tables, Docling + structure-aware chunker for the rest."""
    counter = services.embedder.count_tokens
    target, overlap = settings.chunk_target_tokens, settings.chunk_overlap_tokens
    if ext in TABULAR_EXTENSIONS:
        chunks = parse_tabular(path, ext, counter, target)
    else:
        chunks = chunk_pages(parse_with_docling(path), counter, target, overlap)
    pages = max((c.page_number for c in chunks), default=0)
    return ParsedDocument(chunks=chunks, page_count=pages)


def build_points(
    *, doc_id: str, filename: str, department: str, allowed_roles: list[str],
    content_sha: str, run_id: str, chunks: list[Chunk],
    dense: list[list[float]], sparse: list[tuple[list[int], list[float]]],
) -> list[qm.PointStruct]:
    created_at = datetime.now(timezone.utc).isoformat()
    points = []
    for i, (c, d, (s_idx, s_val)) in enumerate(zip(chunks, dense, sparse)):
        points.append(qm.PointStruct(
            id=str(uuid.uuid4()),
            vector={DENSE_VECTOR: d, SPARSE_VECTOR: qm.SparseVector(indices=s_idx, values=s_val)},
            payload={
                # mandatory metadata
                "doc_id": doc_id, "filename": filename, "page_number": c.page_number,
                "department": department, "allowed_roles": allowed_roles, "created_at": created_at,
                # retrieval / citation support
                "chunk_index": i, "text": c.text, "heading_path": c.heading_path,
                "kind": c.kind, "location": c.location, "pii_types": c.pii_types,
                "content_sha": content_sha, "run_id": run_id,
            },
        ))
    return points


async def _audit(db, action: str, doc_id: str, detail: dict) -> None:
    db.add(AuditLog(action=action, resource_type="document", resource_id=doc_id, detail=detail))


async def _bump_cache_epoch(ctx: dict) -> None:
    """Invalidate semantic-cache entries: the knowledge base just changed."""
    try:
        await ctx["redis"].incr("kb:epoch")
    except Exception:  # noqa: BLE001
        log.warning("could not bump kb:epoch")


MAX_LOCK_WAITS = 28   # worker max_tries is 30; each wait defers the job by 10 s


async def ingest_document(ctx: dict, doc_id: str) -> dict:
    """Entry point: one run per document at a time. A second job waits (arq Retry) and then
    re-reads the registry row, so it always processes the latest version."""
    redis, token = ctx["redis"], uuid.uuid4().hex
    if not await acquire(redis, doc_id, token):
        if ctx.get("job_try", 1) >= MAX_LOCK_WAITS:
            log.error("giving up on %s: another ingestion held the lock too long", doc_id)
            return {"doc_id": doc_id, "result": "busy"}
        raise Retry(defer=10)
    try:
        return await _ingest(ctx, doc_id)
    finally:
        await release(redis, doc_id, token)


async def _ingest(ctx: dict, doc_id: str) -> dict:
    svc: IngestServices = ctx["services"]
    did = uuid.UUID(doc_id)
    run_id = uuid.uuid4().hex

    async with SessionLocal() as db:
        doc = await db.get(Document, did)
        if doc is None:
            return {"doc_id": doc_id, "result": "missing"}
        my_sha, filename, department = doc.sha256, doc.filename, doc.department

    path = Path(settings.upload_dir) / doc_id / filename
    ext = path.suffix.lower()

    try:
        if await asyncio.to_thread(sha256_file, path) != my_sha:
            return {"doc_id": doc_id, "result": "superseded"}   # a newer upload owns this row now

        async with SessionLocal() as db:
            doc = await db.get(Document, did)
            if doc is None or doc.sha256 != my_sha:
                return {"doc_id": doc_id, "result": "superseded"}
            doc.status, doc.error = DocumentStatus.PROCESSING, None
            await db.commit()

        parsed = await asyncio.to_thread(parse_file, path, ext, svc)
        if not parsed.chunks:
            hint = " (scanned PDF? set DOCLING_OCR=true)" if ext == ".pdf" else ""
            raise IngestError(f"No extractable text found{hint}")

        pii_types = await asyncio.to_thread(svc.scanner.tag_chunks, parsed.chunks)
        texts = [c.embed_text() for c in parsed.chunks]
        dense = await asyncio.to_thread(svc.embedder.dense_docs, texts)
        sparse = await asyncio.to_thread(svc.embedder.sparse_docs, texts)

        # --- commit phase: read current roles, write points ---
        async with SessionLocal() as db:
            doc = await db.get(Document, did)
            if doc is None or doc.sha256 != my_sha:
                return {"doc_id": doc_id, "result": "superseded"}
            roles = list(doc.allowed_roles)
        points = build_points(
            doc_id=doc_id, filename=filename, department=department, allowed_roles=roles,
            content_sha=my_sha, run_id=run_id, chunks=parsed.chunks, dense=dense, sparse=sparse,
        )
        await svc.store.ensure_collection_exists()
        await svc.store.upsert_points(points)

        # --- post-check: did anything change while we were writing? ---
        async with SessionLocal() as db:
            doc = await db.get(Document, did)
            if doc is None:                                    # deleted mid-ingest
                await svc.store.delete_by_doc_id(doc_id)
                return {"doc_id": doc_id, "result": "deleted"}
            if doc.sha256 != my_sha:                           # newer upload took over
                await svc.store.delete_run(doc_id, run_id)
                return {"doc_id": doc_id, "result": "superseded"}
            if sorted(doc.allowed_roles) != sorted(roles):     # roles changed mid-ingest
                await svc.store.set_allowed_roles(doc_id, doc.allowed_roles)
            await svc.store.delete_other_runs(doc_id, run_id)  # drop previous version
            doc.status = DocumentStatus.READY
            doc.error = None
            doc.page_count = parsed.page_count
            doc.chunk_count = len(points)
            doc.pii_entity_types = pii_types
            await _audit(db, "document_ingested", doc_id,
                         {"chunks": len(points), "pages": parsed.page_count, "pii_types": pii_types})
            await db.commit()
        await _bump_cache_epoch(ctx)
        log.info("ingested %s (%s): %d chunks", filename, doc_id, len(points))
        return {"doc_id": doc_id, "result": "ready", "chunks": len(points)}

    except Exception as exc:  # noqa: BLE001
        log.exception("ingestion failed for %s", doc_id)
        try:
            await svc.store.delete_run(doc_id, run_id)         # roll back partial writes
        except Exception:  # noqa: BLE001
            log.exception("rollback of run %s failed", run_id)
        async with SessionLocal() as db:
            doc = await db.get(Document, did)
            if doc is not None and doc.sha256 == my_sha:
                doc.status = DocumentStatus.FAILED
                doc.error = f"{type(exc).__name__}: {exc}"[:1000]
                await _audit(db, "document_ingest_failed", doc_id, {"error": doc.error})
                await db.commit()
        return {"doc_id": doc_id, "result": "failed"}
