"""Persistent chat history in Postgres.

Rules: stored text is already masked; only the owner can read a session (other users get 404, never
403); replayed answers are re-checked against the user's CURRENT access (see history_logic).
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.models import ChatMessage, ChatSession, Document
from app.db.session import SessionLocal
from app.services.history_logic import apply_revocation, cited_doc_ids, make_title

log = logging.getLogger(__name__)


class SessionAccessError(Exception):
    """The session id exists but belongs to someone else (callers answer 404)."""


class ChatHistory:
    def __init__(self, max_context: int):
        self.max_context = max_context

    @staticmethod
    async def _accessible(db, doc_ids: set[str], roles) -> set[str]:
        ids = []
        for d in doc_ids:
            try:
                ids.append(uuid.UUID(d))
            except ValueError:
                continue
        if not ids or not roles:
            return set()
        rows = await db.execute(select(Document.id).where(
            Document.id.in_(ids), Document.allowed_roles.overlap(sorted(roles))))
        return {str(r) for r in rows.scalars()}

    async def assert_access(self, user_id: str, session_id: str) -> None:
        async with SessionLocal() as db:
            owner = (await db.execute(
                select(ChatSession.user_id).where(ChatSession.id == session_id))).scalar_one_or_none()
        if owner is not None and str(owner) != str(user_id):
            raise SessionAccessError()

    async def context(self, user_id: str, session_id: str, roles) -> list[dict]:
        """Last N visible messages, used as conversation context for follow-up questions."""
        async with SessionLocal() as db:
            rows = (await db.execute(
                select(ChatMessage).join(ChatSession, ChatSession.id == ChatMessage.session_id)
                .where(ChatMessage.session_id == session_id, ChatSession.user_id == uuid.UUID(str(user_id)))
                .order_by(ChatMessage.id.desc()).limit(self.max_context))).scalars().all()
            msgs = [{"role": m.role, "content": m.content, "citations": m.citations} for m in reversed(rows)]
            accessible = await self._accessible(db, cited_doc_ids(msgs), roles)
        return [{"role": m["role"], "content": m["content"]}
                for m in apply_revocation(msgs, accessible) if not m["redacted"]]

    async def append_turn(self, user_id: str, session_id: str, question: str, answer: str,
                          citations: list, outcome: str) -> None:
        uid = uuid.UUID(str(user_id))
        async with SessionLocal() as db:
            await db.execute(pg_insert(ChatSession).values(
                id=session_id, user_id=uid, title=make_title(question)).on_conflict_do_nothing(index_elements=["id"]))
            owner = (await db.execute(
                select(ChatSession.user_id).where(ChatSession.id == session_id))).scalar_one()
            if owner != uid:                      # defence in depth; the route also checks first
                await db.rollback()
                raise SessionAccessError()
            db.add(ChatMessage(session_id=session_id, role="user", content=question))
            db.add(ChatMessage(session_id=session_id, role="assistant", content=answer,
                               citations=citations or [], outcome=outcome))
            await db.execute(update(ChatSession).where(ChatSession.id == session_id)
                             .values(updated_at=func.now()))
            await db.commit()

    async def list_sessions(self, user_id: str, limit: int, offset: int) -> list[dict]:
        async with SessionLocal() as db:
            rows = (await db.execute(
                select(ChatSession).where(ChatSession.user_id == uuid.UUID(str(user_id)))
                .order_by(ChatSession.updated_at.desc()).limit(limit).offset(offset))).scalars().all()
        return [{"id": s.id, "title": s.title, "created_at": s.created_at, "updated_at": s.updated_at}
                for s in rows]

    async def get_messages(self, user_id: str, session_id: str, roles) -> dict | None:
        async with SessionLocal() as db:
            sess = (await db.execute(select(ChatSession).where(
                ChatSession.id == session_id, ChatSession.user_id == uuid.UUID(str(user_id))))).scalar_one_or_none()
            if sess is None:
                return None
            rows = (await db.execute(select(ChatMessage).where(ChatMessage.session_id == session_id)
                                     .order_by(ChatMessage.id).limit(500))).scalars().all()
            msgs = [{"id": m.id, "role": m.role, "content": m.content, "citations": m.citations,
                     "outcome": m.outcome, "created_at": m.created_at} for m in rows]
            accessible = await self._accessible(db, cited_doc_ids(msgs), roles)
        return {"id": sess.id, "title": sess.title, "messages": apply_revocation(msgs, accessible)}

    async def delete_session(self, user_id: str, session_id: str) -> bool:
        async with SessionLocal() as db:
            res = await db.execute(delete(ChatSession).where(
                ChatSession.id == session_id, ChatSession.user_id == uuid.UUID(str(user_id))))
            await db.commit()
        return res.rowcount > 0

    async def delete_all(self, user_id: str) -> int:
        async with SessionLocal() as db:
            res = await db.execute(delete(ChatSession).where(ChatSession.user_id == uuid.UUID(str(user_id))))
            await db.commit()
        return res.rowcount

    async def purge_older_than(self, days: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        async with SessionLocal() as db:
            res = await db.execute(delete(ChatSession).where(ChatSession.updated_at < cutoff))
            await db.commit()
        return res.rowcount
