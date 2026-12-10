"""Runs one chat turn and yields UI events: step | citations | token | done | error.

Shared by the streaming endpoint (/chat/stream) and the plain JSON one (/chat), so both take
exactly the same code path. Answers are fully generated and PII-scanned BEFORE any text is
streamed; the token events replay the already-safe answer in small pieces.
"""
import asyncio
import hashlib
import logging
import time
from typing import AsyncIterator

from app.agent.text_utils import split_for_stream
from app.core.observability import get_callbacks
from app.db.models import AuditLog
from app.db.session import SessionLocal

log = logging.getLogger(__name__)


async def _audit(user_id: str, action: str, detail: dict) -> None:
    try:
        async with SessionLocal() as db:
            db.add(AuditLog(user_id=user_id, action=action, resource_type="chat", detail=detail))
            await db.commit()
    except Exception:  # noqa: BLE001
        log.warning("audit write failed", exc_info=True)


async def run_chat(deps, graph, *, user_id: str, roles: list[str], message: str,
                   session_id: str) -> AsyncIterator[dict]:
    started = time.perf_counter()
    try:
        history = await deps.history.context(user_id, session_id, roles) if deps.history else []
        state = {"query": message, "history": history, "user_roles": sorted(roles),
                 "attempt": 0, "timings": {}}
        config = {
            "callbacks": get_callbacks(), "recursion_limit": 30,
            "metadata": {"langfuse_user_id": user_id, "langfuse_session_id": session_id},
        }
        final: dict = {}
        async for mode, data in graph.astream(state, config=config, stream_mode=["custom", "values"]):
            if mode == "custom":
                yield data
            else:
                final = data

        answer, citations = final.get("answer", ""), final.get("citations", [])
        outcome = final.get("outcome", "error")

        if citations:
            yield {"type": "citations", "citations": citations}
        for piece in split_for_stream(answer):
            yield {"type": "token", "text": piece}
            await asyncio.sleep(0.012)

        # ---- post-processing (history, cache, audit); never blocks or breaks the reply ----
        total_ms = int((time.perf_counter() - started) * 1000)
        if (outcome in ("answered", "declined", "clarify", "out_of_scope", "cache_hit")
                and deps.history and final.get("masked_query")):
            try:                                  # stored text is the MASKED question and the final answer
                await deps.history.append_turn(user_id, session_id, final["masked_query"],
                                               answer, citations, outcome)
            except Exception:  # noqa: BLE001
                log.warning("saving chat history failed", exc_info=True)
        if (outcome == "answered" and deps.cache is not None and not history
                and final.get("cache_embedding")):
            try:
                await deps.cache.store(sorted(roles), final["cache_embedding"],
                                       {"answer": answer, "citations": citations})
            except Exception:  # noqa: BLE001
                log.warning("cache store failed", exc_info=True)

        if outcome == "blocked" or final.get("block_reason"):
            await _audit(user_id, "guardrail_blocked", {
                "reason": final.get("block_reason"), "query_len": len(message),
                "query_sha": hashlib.sha256(message.encode()).hexdigest()[:16]})   # no raw text kept
        await _audit(user_id, "chat", {
            "outcome": outcome, "ms": total_ms, "timings": final.get("timings", {}),
            "chunks": len(final.get("relevant", [])), "cache_hit": bool(final.get("cache_hit")),
            "pii_in_query": final.get("pii_in_query", []), "pii_in_output": final.get("pii_in_output", []),
            "degraded": final.get("degraded", [])})

        yield {"type": "done", "outcome": outcome, "ms": total_ms, "session_id": session_id,
               "degraded": final.get("degraded", [])}
    except Exception:  # noqa: BLE001
        log.exception("chat run failed")
        yield {"type": "error", "message": "Something went wrong. Please try again."}
