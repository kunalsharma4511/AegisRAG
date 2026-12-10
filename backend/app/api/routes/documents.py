"""Document registry + upload API (admin and hr).

Visibility: admin sees every document; hr sees documents whose allowed_roles include one of their
roles, plus anything they uploaded. Modify/delete: admin, or the hr user who uploaded it.
"""
import asyncio
import hashlib
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_roles
from app.core.config import settings
from app.core.net import client_ip
from app.core.roles import RoleName, normalize_allowed_roles
from app.db.models import AuditLog, Document, DocumentStatus
from app.db.session import get_db
from app.ingestion.dedupe import ExistingDoc, UploadAction, decide_upload_action
from app.ingestion.files import SUPPORTED_EXTENSIONS, sanitize_filename, sniff_ok
from app.services.cache import safe_bump_epoch

router = APIRouter(prefix="/documents", tags=["documents"])

_DEPT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,49}$")


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    department: str
    allowed_roles: list[str]
    status: DocumentStatus
    error: str | None
    page_count: int | None
    chunk_count: int | None
    pii_entity_types: list[str]
    sha256: str
    uploaded_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class UploadResponse(BaseModel):
    action: str
    document: DocumentOut


def _ip(request: Request) -> str | None:
    return client_ip(request, settings.trust_proxy)


def _can_modify(user: CurrentUser, doc: Document) -> bool:
    return user.is_admin or doc.uploaded_by == user.id


def _visible_clause(user: CurrentUser):
    if user.is_admin:
        return None
    return or_(Document.allowed_roles.overlap(sorted(user.roles)), Document.uploaded_by == user.id)


async def _stream_to_tmp(file: UploadFile, tmp: Path) -> tuple[str, int, bytes]:
    tmp.parent.mkdir(parents=True, exist_ok=True)
    h, size, head = hashlib.sha256(), 0, b""
    with open(tmp, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.max_upload_bytes:
                raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB")
            if not head:
                head = chunk[:4096]
            h.update(chunk)
            await asyncio.to_thread(f.write, chunk)
    if size == 0:
        raise HTTPException(400, "Empty file")
    return h.hexdigest(), size, head


def _place_file(tmp: Path, doc_id: uuid.UUID, filename: str) -> None:
    """Move the upload into UPLOAD_DIR/<doc_id>/, replacing any previous version."""
    d = Path(settings.upload_dir) / str(doc_id)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.iterdir():
        old.unlink(missing_ok=True)
    os.replace(tmp, d / filename)


@router.post("", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    department: str = Form("general"),
    allowed_roles: str = Form(..., description="comma-separated, e.g. 'hr,employee'"),
    user: CurrentUser = Depends(require_roles(RoleName.HR)),
    db: AsyncSession = Depends(get_db),
):
    try:
        filename = sanitize_filename(file.filename or "")
    except ValueError:
        raise HTTPException(400, "Invalid filename")
    ext = Path(filename).suffix
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported type. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")

    department = department.strip().lower() or "general"
    if not _DEPT_RE.match(department):
        raise HTTPException(422, "department must be lowercase letters, digits, '-' or '_'")
    try:
        roles = normalize_allowed_roles(r.strip() for r in allowed_roles.split(",") if r.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if roles == [RoleName.ADMIN.value] and "admin" not in allowed_roles:
        raise HTTPException(422, "allowed_roles must name at least one role")

    store = request.app.state.qdrant
    tmp = Path(settings.upload_dir) / ".tmp" / uuid.uuid4().hex
    try:
        sha, size, head = await _stream_to_tmp(file, tmp)
        if not sniff_ok(ext, head):
            raise HTTPException(415, f"File content does not look like a {ext} file")

        existing = (await db.execute(
            select(Document).where(Document.department == department, Document.filename == filename)
        )).scalar_one_or_none()
        if existing and not _can_modify(user, existing):
            raise HTTPException(403, "A document with this name already exists in this department")

        action = decide_upload_action(
            ExistingDoc(existing.sha256, existing.status.value, list(existing.allowed_roles), existing.updated_at)
            if existing else None,
            sha, roles, now=datetime.now(timezone.utc),
        )

        if action == UploadAction.UNCHANGED:
            return UploadResponse(action=action.value, document=DocumentOut.model_validate(existing))

        # Roles changed on an existing doc: narrow/widen access in Qdrant FIRST, so a narrowing
        # takes effect immediately even if re-ingestion is slow. (No-op if no points exist yet.)
        if existing and sorted(existing.allowed_roles) != roles:
            await store.set_allowed_roles(str(existing.id), roles)

        if action == UploadAction.ROLES_ONLY:
            before = list(existing.allowed_roles)
            existing.allowed_roles = roles
            db.add(AuditLog(user_id=user.id, action="document_roles_changed", resource_type="document",
                            resource_id=str(existing.id), detail={"before": before, "after": roles}, ip=_ip(request)))
            await db.commit()
            await safe_bump_epoch(request.app.state.redis)
            await db.refresh(existing)
            return UploadResponse(action=action.value, document=DocumentOut.model_validate(existing))

        if action == UploadAction.CREATE:
            doc = Document(
                filename=filename, sha256=sha, department=department, allowed_roles=roles,
                status=DocumentStatus.PENDING, pii_entity_types=[], uploaded_by=user.id,
            )
            db.add(doc)
            try:
                await db.flush()
            except IntegrityError:           # concurrent upload of the same name won the race
                await db.rollback()
                raise HTTPException(409, "Upload conflict, please retry")
        else:                                # NEW_VERSION or RETRY
            doc = existing
            doc.sha256, doc.allowed_roles = sha, roles
            doc.status, doc.error = DocumentStatus.PENDING, None

        await asyncio.to_thread(_place_file, tmp, doc.id, filename)
        db.add(AuditLog(user_id=user.id, action=f"document_{action.value}", resource_type="document",
                        resource_id=str(doc.id),
                        detail={"filename": filename, "department": department, "roles": roles, "bytes": size},
                        ip=_ip(request)))
        await db.commit()
        await safe_bump_epoch(request.app.state.redis)

        try:
            await request.app.state.arq.enqueue_job("ingest_document", str(doc.id))
        except Exception:  # noqa: BLE001
            doc.status, doc.error = DocumentStatus.FAILED, "Could not enqueue ingestion job"
            await db.commit()
            raise HTTPException(503, "Ingestion queue unavailable; re-upload to retry")

        await db.refresh(doc)
        return UploadResponse(action=action.value, document=DocumentOut.model_validate(doc))
    finally:
        tmp.unlink(missing_ok=True)


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    user: CurrentUser = Depends(require_roles(RoleName.HR)), db: AsyncSession = Depends(get_db)
):
    stmt = select(Document).order_by(Document.created_at.desc())
    clause = _visible_clause(user)
    if clause is not None:
        stmt = stmt.where(clause)
    return (await db.execute(stmt)).scalars().all()


@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: uuid.UUID,
    user: CurrentUser = Depends(require_roles(RoleName.HR)),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Document).where(Document.id == doc_id)
    clause = _visible_clause(user)
    if clause is not None:
        stmt = stmt.where(clause)
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: uuid.UUID,
    request: Request,
    user: CurrentUser = Depends(require_roles(RoleName.HR)),
    db: AsyncSession = Depends(get_db),
):
    """Hard delete: Qdrant points first (so nothing stays searchable), then the registry row."""
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    if not _can_modify(user, doc):
        raise HTTPException(403, "Only an admin or the uploader can delete this document")

    try:
        await request.app.state.qdrant.delete_by_doc_id(str(doc.id))
    except Exception:  # noqa: BLE001
        raise HTTPException(502, "Vector store unavailable; document NOT deleted, please retry")

    detail = {"filename": doc.filename, "department": doc.department}
    await db.delete(doc)
    db.add(AuditLog(user_id=user.id, action="document_deleted", resource_type="document",
                    resource_id=str(doc_id), detail=detail, ip=_ip(request)))
    await db.commit()
    await safe_bump_epoch(request.app.state.redis)

    d = Path(settings.upload_dir) / str(doc_id)
    if d.exists():
        for f in d.iterdir():
            f.unlink(missing_ok=True)
        d.rmdir()


@router.post("/{doc_id}/reindex", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def reindex_document(
    doc_id: uuid.UUID,
    request: Request,
    user: CurrentUser = Depends(require_roles(RoleName.HR)),
    db: AsyncSession = Depends(get_db),
):
    """Rebuild a document's vectors from the stored original (e.g. after a Qdrant reset)."""
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    if not _can_modify(user, doc):
        raise HTTPException(403, "Only an admin or the uploader can re-index this document")
    if not (Path(settings.upload_dir) / str(doc.id) / doc.filename).exists():
        raise HTTPException(409, "The original file is no longer stored; please upload it again")

    in_flight = doc.status in (DocumentStatus.PENDING, DocumentStatus.PROCESSING)
    if in_flight and datetime.now(timezone.utc) - doc.updated_at < timedelta(minutes=45):
        raise HTTPException(409, "This document is already being processed; wait for it to finish")

    doc.status, doc.error = DocumentStatus.PENDING, None
    db.add(AuditLog(user_id=user.id, action="document_reindex", resource_type="document",
                    resource_id=str(doc.id), detail={"filename": doc.filename}, ip=_ip(request)))
    await db.commit()
    await safe_bump_epoch(request.app.state.redis)
    try:
        await request.app.state.arq.enqueue_job("ingest_document", str(doc.id))
    except Exception:  # noqa: BLE001
        doc.status, doc.error = DocumentStatus.FAILED, "Could not enqueue ingestion job"
        await db.commit()
        raise HTTPException(503, "Ingestion queue unavailable; try again")
    await db.refresh(doc)
    return doc
