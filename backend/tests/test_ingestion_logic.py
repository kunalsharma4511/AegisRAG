from datetime import datetime, timedelta, timezone

import pytest

from app.ingestion.dedupe import ExistingDoc, UploadAction, decide_upload_action
from app.ingestion.files import sanitize_filename, sniff_ok

NOW = datetime(2026, 11, 26, tzinfo=timezone.utc)


def _doc(sha="a", status="ready", roles=("admin", "hr"), age=timedelta(minutes=1)):
    return ExistingDoc(sha, status, list(roles), NOW - age)


def test_new_file_creates():
    assert decide_upload_action(None, "a", ["admin"], NOW) == UploadAction.CREATE


def test_same_hash_same_roles_skips():
    assert decide_upload_action(_doc(), "a", ["hr", "admin"], NOW) == UploadAction.UNCHANGED


def test_same_hash_new_roles_only_updates_roles():
    assert decide_upload_action(_doc(), "a", ["admin", "employee", "hr"], NOW) == UploadAction.ROLES_ONLY


def test_new_hash_means_new_version_even_if_roles_same():
    assert decide_upload_action(_doc(), "b", ["admin", "hr"], NOW) == UploadAction.NEW_VERSION


def test_failed_doc_same_hash_is_retried():
    assert decide_upload_action(_doc(status="failed"), "a", ["admin", "hr"], NOW) == UploadAction.RETRY


def test_in_flight_doc_is_not_duplicated_but_stale_one_is_retried():
    fresh = _doc(status="processing", age=timedelta(minutes=2))
    stale = _doc(status="processing", age=timedelta(hours=2))
    assert decide_upload_action(fresh, "a", ["admin", "hr"], NOW) == UploadAction.UNCHANGED
    assert decide_upload_action(stale, "a", ["admin", "hr"], NOW) == UploadAction.RETRY


def test_sanitize_filename():
    assert sanitize_filename("../../etc/passwd.PDF") == "passwd.pdf"
    assert sanitize_filename("C:\\docs\\Q3 report (final).docx") == "Q3 report (final).docx"
    assert sanitize_filename("bad<>name?.md") == "bad__name_.md"
    with pytest.raises(ValueError):
        sanitize_filename("...")
    with pytest.raises(ValueError):
        sanitize_filename("")


def test_sniff():
    assert sniff_ok(".pdf", b"%PDF-1.7 ...") and not sniff_ok(".pdf", b"MZ\x90\x00")
    assert sniff_ok(".docx", b"PK\x03\x04rest") and not sniff_ok(".xlsx", b"%PDF")
    assert sniff_ok(".csv", b"a,b\n1,2") and not sniff_ok(".csv", b"a\x00b")
    assert not sniff_ok(".exe", b"anything")
