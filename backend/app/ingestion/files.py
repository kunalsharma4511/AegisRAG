"""Upload helpers: filename sanitising and cheap content sniffing. No heavy imports."""
import hashlib
import os
import re
from pathlib import Path

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".csv", ".md", ".html"}
TABULAR_EXTENSIONS = {".csv", ".xlsx"}

_BAD_CHARS = re.compile(r"[^\w.\- ()]", re.UNICODE)


def sanitize_filename(name: str) -> str:
    """Strip directories and unsafe characters; keep a lower-cased extension."""
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    stem, ext = os.path.splitext(base)
    stem = _BAD_CHARS.sub("_", stem).strip(" .")
    if not stem:
        raise ValueError("invalid filename")
    return stem[:150] + ext.lower()


def sniff_ok(ext: str, head: bytes) -> bool:
    """Check the first bytes really look like the claimed type (extension alone is not trusted)."""
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in (".docx", ".xlsx"):
        return head.startswith(b"PK\x03\x04")
    if ext in (".md", ".csv", ".html"):
        return b"\x00" not in head
    return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
