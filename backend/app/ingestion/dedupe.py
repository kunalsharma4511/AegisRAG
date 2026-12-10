"""Decide what an upload means, given what is already registered. Pure logic, easy to test."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class UploadAction(StrEnum):
    CREATE = "create"            # new (department, filename)
    UNCHANGED = "unchanged"      # same bytes, same roles: skip
    ROLES_ONLY = "roles_only"    # same bytes, new roles: update payload, no re-embedding
    NEW_VERSION = "new_version"  # different bytes: re-ingest
    RETRY = "retry"              # same bytes but previous run failed or got stuck: re-ingest


@dataclass(frozen=True)
class ExistingDoc:
    sha256: str
    status: str                  # "pending" | "processing" | "ready" | "failed"
    allowed_roles: list[str]
    updated_at: datetime


def decide_upload_action(
    existing: ExistingDoc | None,
    sha256: str,
    allowed_roles: list[str],
    now: datetime,
    stale_after: timedelta = timedelta(minutes=45),
) -> UploadAction:
    if existing is None:
        return UploadAction.CREATE
    if existing.sha256 != sha256:
        return UploadAction.NEW_VERSION
    if existing.status == "failed":
        return UploadAction.RETRY
    # A job that never finished (worker crashed) must not block re-upload forever.
    if existing.status in ("pending", "processing") and now - existing.updated_at > stale_after:
        return UploadAction.RETRY
    if sorted(existing.allowed_roles) != sorted(allowed_roles):
        return UploadAction.ROLES_ONLY
    return UploadAction.UNCHANGED
