"""Pure helpers for chat history (no database or settings imports)."""

REVOKED_NOTICE = "This answer used a source you no longer have access to, so it is hidden."


def make_title(text: str, limit: int = 60) -> str:
    t = " ".join(text.split())
    if not t:
        return "New chat"
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def cited_doc_ids(messages: list[dict]) -> set[str]:
    return {str(c["doc_id"]) for m in messages for c in (m.get("citations") or []) if c.get("doc_id")}


def apply_revocation(messages: list[dict], accessible_doc_ids: set[str]) -> list[dict]:
    """Hide assistant answers whose sources the user can no longer read.

    A stored answer was produced under the access the user had THEN. If a cited document was
    deleted or its roles no longer include any of the user's roles, replaying the answer (or its
    snippets) would leak that content, so it is replaced by a notice. A citation without a
    doc_id cannot be checked and is treated as revoked.
    """
    out = []
    for m in messages:
        citations = m.get("citations") or []
        revoked = m.get("role") == "assistant" and any(
            not c.get("doc_id") or str(c["doc_id"]) not in accessible_doc_ids for c in citations
        )
        if revoked:
            out.append({**m, "content": REVOKED_NOTICE, "citations": [], "redacted": True})
        else:
            out.append({**m, "redacted": False})
    return out
