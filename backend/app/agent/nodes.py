"""LangGraph nodes. `make_nodes(deps)` closes over the services so nodes stay plain async functions.

RBAC boundary: `retrieve` passes `state["user_roles"]` (set by the API from the verified user) to
QdrantStore.hybrid_search, which applies the role filter inside the Qdrant query. No LLM ever sees
or chooses roles.
"""
import asyncio
import functools
import logging
import time

from app.agent import prompts as P
from app.agent.text_utils import escape_source_text, extract_citations, parse_json
from app.core.concurrency import run_blocking
from app.services.llm import LLMError

log = logging.getLogger(__name__)

ROLE_LABELS = {"hr": "HR", "engineering": "Engineering", "employee": "General"}


def search_label(roles: list[str]) -> str:
    if "admin" in roles:
        return "Searching all company docs"
    labels = [ROLE_LABELS[r] for r in sorted(roles) if r in ROLE_LABELS]
    return f"Searching {' & '.join(labels) or 'accessible'} docs"


def _emit(event: dict) -> None:
    """Push a step event to the SSE stream; silently a no-op outside a streaming run (tests)."""
    try:
        from langgraph.config import get_stream_writer
        get_stream_writer()(event)
    except Exception:  # noqa: BLE001
        pass


def step(step_id: str, label):
    """Wrap a node: emit running/done events and record its latency."""
    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(state):
            t0 = time.perf_counter()
            _emit({"type": "step", "step": step_id, "status": "running",
                   "label": label(state) if callable(label) else label})
            out = await fn(state)
            ms = int((time.perf_counter() - t0) * 1000)
            _emit({"type": "step", "step": step_id, "status": "done",
                   "label": label(state) if callable(label) else label, "ms": ms})
            out["timings"] = {**state.get("timings", {}), step_id: ms}
            return out
        return wrapper
    return deco


def _degraded(state, step_name: str) -> list[str]:
    """Record that an LLM step failed and was skipped, so the answer is not silently lower quality."""
    return [*state.get("degraded", []), step_name]


def _history_text(history: list[dict], limit: int = 500) -> str:
    if not history:
        return "(none)"
    return "\n".join(f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content'][:limit]}" for m in history)


def point_to_chunk(p) -> dict:
    pl = p.payload or {}
    return {
        "id": str(p.id), "text": pl.get("text", ""), "filename": pl.get("filename", ""),
        "page_number": pl.get("page_number", 1), "department": pl.get("department"),
        "heading_path": pl.get("heading_path") or [], "location": pl.get("location"),
        "kind": pl.get("kind"), "doc_id": pl.get("doc_id"), "retrieval_score": float(p.score or 0.0),
    }


def make_nodes(deps):
    s = deps.settings
    fast = deps.llms.fast

    # 1 ---------------------------------------------------------------- input guardrail
    @step("guardrails", "Checking guardrails")
    async def input_guard(state):
        query = state["query"].strip()
        try:
            verdict = await run_blocking(deps.guard.scan, query)
            if not verdict.allowed:
                return {"blocked": True, "block_reason": verdict.reason, "outcome": "blocked",
                        "answer": P.REFUSAL_MESSAGE, "citations": [], "masked_query": ""}
            masked, types = await run_blocking(deps.presidio.mask, query)
        except Exception:  # noqa: BLE001  fail closed: if we cannot vet the input we do not answer
            log.exception("input guardrail failed")
            return {"blocked": True, "block_reason": "guard_error", "outcome": "error",
                    "answer": P.UNAVAILABLE_MESSAGE, "citations": [], "masked_query": ""}
        return {"blocked": False, "masked_query": masked, "pii_in_query": types}

    # 1b --------------------------------------------------------------- semantic cache
    @step("cache", "Checking cache")
    async def cache_lookup(state):
        if deps.cache is None or state.get("history"):     # follow-ups depend on the conversation
            return {"cache_hit": False}
        try:
            emb = await run_blocking(deps.embedder.dense_query, state["masked_query"])
            hit = await deps.cache.lookup(state["user_roles"], emb)
        except Exception:  # noqa: BLE001  the cache is an optimisation, never a dependency
            log.warning("cache lookup failed", exc_info=True)
            return {"cache_hit": False}
        if hit:
            return {"cache_hit": True, "cache_embedding": emb, "answer": hit["answer"],
                    "citations": hit["citations"], "outcome": "cache_hit"}
        return {"cache_hit": False, "cache_embedding": emb}

    # 2 ---------------------------------------------------------------- router
    @step("router", "Understanding your question")
    async def router(state):
        system = P.ROUTER_PROMPT.replace("{scope}", s.scope_description)
        user = f"Conversation so far:\n{_history_text(state.get('history', []))}\n\nLatest question: {state['masked_query']}"
        router_failed = False
        try:
            data = parse_json(await fast.complete(
                [{"role": "system", "content": system}, {"role": "user", "content": user}],
                json_mode=True, max_tokens=150))
        except LLMError as exc:
            log.warning("router failed (%s); defaulting to rag_search", exc)
            data = None
            router_failed = True
        intent = (data or {}).get("intent")
        if intent == "out_of_scope":
            return {"intent": intent, "outcome": "out_of_scope", "answer": P.OUT_OF_SCOPE_MESSAGE, "citations": []}
        if intent == "clarify":
            q = str((data or {}).get("clarifying_question") or "").strip() or P.CLARIFY_DEFAULT
            return {"intent": intent, "outcome": "clarify", "answer": q[:400], "citations": []}
        out = {"intent": "rag_search"}      # unknown/failed routing falls through to (RBAC-filtered) search
        if router_failed:
            out["degraded"] = _degraded(state, "router")
        return out

    # 3 ---------------------------------------------------------------- query transformation
    @step("transform", "Refining the search")
    async def transform(state):
        q, history = state["masked_query"], state.get("history", [])
        if not history and len(q.split()) <= 12:             # short, self-contained: skip the LLM call
            return {"standalone_query": q, "sub_queries": [q], "attempt": 0}
        user = f"Conversation so far:\n{_history_text(history)}\n\nLatest question: {q}"
        transform_failed = False
        try:
            data = parse_json(await fast.complete(
                [{"role": "system", "content": P.TRANSFORM_PROMPT}, {"role": "user", "content": user}],
                json_mode=True, max_tokens=250))
        except LLMError as exc:
            log.warning("transform failed (%s); using original question", exc)
            data = None
            transform_failed = True
        standalone = str((data or {}).get("standalone") or q).strip()[:400]
        subs = [str(x).strip()[:300] for x in ((data or {}).get("sub_queries") or []) if str(x).strip()][:3]
        out = {"standalone_query": standalone, "sub_queries": subs or [standalone], "attempt": 0}
        if transform_failed:
            out["degraded"] = _degraded(state, "transform")
        return out

    # 4 ---------------------------------------------------------------- hybrid retrieve + rerank
    @step("retrieve", lambda st: search_label(st.get("user_roles", [])))
    async def retrieve(state):
        roles = state["user_roles"]

        async def search_one(q: str):
            dense, sparse = await asyncio.gather(
                run_blocking(deps.embedder.dense_query, q), run_blocking(deps.embedder.sparse_query, q))
            return await deps.store.hybrid_search(dense, sparse[0], sparse[1], roles, limit=s.retrieve_top_k)

        results = await asyncio.gather(*(search_one(q) for q in state["sub_queries"]))
        pool: dict[str, dict] = {}
        for points in results:
            for p in points:
                c = point_to_chunk(p)
                if c["id"] not in pool or c["retrieval_score"] > pool[c["id"]]["retrieval_score"]:
                    pool[c["id"]] = c
        merged = sorted(pool.values(), key=lambda c: c["retrieval_score"], reverse=True)[:40]
        top = await run_blocking(deps.reranker.rerank, state["standalone_query"], merged, s.rerank_top_n)
        # Mask ONCE here, so neither the grader nor the generator (both external LLM calls) ever
        # sees raw PII, and the citation snippets reuse the same masked text.
        if s.mask_context_for_llm or s.mask_citation_snippets:
            masked = await asyncio.gather(*(run_blocking(deps.presidio.mask, c["text"]) for c in top))
            top = [{**c, "masked_text": m} for c, (m, _) in zip(top, masked)]
        else:
            top = [{**c, "masked_text": c["text"]} for c in top]
        log.info("retrieve roles=%s pool=%d top=%s", roles, len(merged),
                 [(c["filename"], c["page_number"], round(c.get("rerank_score", 0.0), 3)) for c in top])
        return {"chunks": top}

    # 5 ---------------------------------------------------------------- relevance grader
    @step("grade", "Grading sources")
    async def grade(state):
        chunks = state.get("chunks", [])
        if not chunks:
            return {"relevant": [], "sufficient": False}
        top_score = chunks[0].get("rerank_score", 0.0)
        if s.grader_skip_score > 0 and top_score >= s.grader_skip_score:
            # the local reranker is confident: save the LLM call (and its tokens)
            log.info("grade skipped: top rerank score %.3f >= %.2f", top_score, s.grader_skip_score)
            return {"relevant": chunks, "sufficient": True}
        listing = "\n".join(
            f"[{i}] ({c['filename']}, p. {c['page_number']}) "
            f"{(c['masked_text'] if s.mask_context_for_llm else c['text'])[:s.grader_chars]}"
            for i, c in enumerate(chunks, 1))
        user = f"Question: {state['standalone_query']}\n\nPassages:\n{listing}"
        try:
            data = parse_json(await deps.llms.grader.complete(
                [{"role": "system", "content": P.GRADER_PROMPT}, {"role": "user", "content": user}],
                json_mode=True, max_tokens=120))
        except LLMError as exc:
            log.warning("grader failed (%s); passing chunks to the generator", exc)
            return {"relevant": chunks, "sufficient": True, "degraded": _degraded(state, "grader")}
        if not data:
            return {"relevant": chunks, "sufficient": True, "degraded": _degraded(state, "grader")}
        log.info("grade relevant=%s sufficient=%s of %d chunks", data.get("relevant"), data.get("sufficient"), len(chunks))
        idx = [int(i) for i in (data.get("relevant") or []) if str(i).isdigit() and 1 <= int(i) <= len(chunks)]
        relevant = [chunks[i - 1] for i in dict.fromkeys(idx)]
        return {"relevant": relevant, "sufficient": bool(data.get("sufficient")) and bool(relevant)}

    def after_grade(state) -> str:
        if state.get("sufficient"):
            return "generate"
        return "retry" if state.get("attempt", 0) < 1 else "decline"

    async def retry_rewrite(state):
        _emit({"type": "step", "step": "retry", "status": "running", "label": "Trying a different search"})
        q = state["standalone_query"]
        try:
            data = parse_json(await fast.complete(
                [{"role": "system", "content": P.RETRY_PROMPT}, {"role": "user", "content": f"Question: {q}"}],
                json_mode=True, max_tokens=100))
            new_q = str((data or {}).get("query") or "").strip()[:300]
        except LLMError:
            new_q = ""
        _emit({"type": "step", "step": "retry", "status": "done", "label": "Trying a different search"})
        out = {"sub_queries": [new_q or f"{q} policy procedure"], "attempt": 1}
        if not new_q:
            out["degraded"] = _degraded(state, "retry")
        return out

    async def decline(state):
        return {"outcome": "declined", "answer": P.DECLINE_MESSAGE, "citations": []}

    # 6 ---------------------------------------------------------------- generator
    @step("generate", "Writing answer")
    async def generate(state):
        sources = state["relevant"][: s.rerank_top_n]      # already carry masked_text (see retrieve)
        context = "\n".join(
            f'<source id="{i}" file="{c["filename"]}" page="{c["page_number"]}">\n'
            f'{escape_source_text(c["masked_text"] if s.mask_context_for_llm else c["text"])}\n</source>'
            for i, c in enumerate(sources, 1))
        user = f"CONTEXT:\n{context}\n\nQUESTION: {state['standalone_query']}"
        try:
            text = (await deps.llms.generator.complete(
                [{"role": "system", "content": P.GENERATOR_PROMPT}, {"role": "user", "content": user}],
                temperature=0.1, max_tokens=900)).strip()
        except LLMError as exc:
            log.error("generator failed: %s", exc)
            return {"outcome": "error", "answer": P.UNAVAILABLE_MESSAGE, "citations": []}
        if P.INSUFFICIENT in text:
            return {"outcome": "declined", "answer": P.DECLINE_MESSAGE, "citations": []}
        cited = extract_citations(text, sources) or sources      # fall back to "sources consulted"
        snippet_key = "masked_text" if s.mask_citation_snippets else "text"
        citations = [{
            "n": n, "filename": c["filename"], "page_number": c["page_number"], "department": c["department"],
            "location": c["location"], "heading_path": c["heading_path"], "chunk_id": c["id"],
            "doc_id": c["doc_id"],
            "snippet": c[snippet_key],
        } for n, c in enumerate(cited, 1)]
        return {"outcome": "answered", "answer": text, "citations": citations}

    # 7 ---------------------------------------------------------------- output guardrail
    @step("output_guard", "Final safety check")
    async def output_guard(state):
        try:
            masked, types = await run_blocking(deps.presidio.mask, state.get("answer", ""))
        except Exception:  # noqa: BLE001  fail closed: never stream an answer we could not scan
            log.exception("output guardrail failed")
            return {"answer": P.UNAVAILABLE_MESSAGE, "citations": [], "outcome": "error"}
        masked = masked.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2009", " ")
        return {"answer": masked, "pii_in_output": types}

    return {
        "input_guard": input_guard, "cache_lookup": cache_lookup, "router": router, "transform": transform,
        "retrieve": retrieve, "grade": grade, "retry_rewrite": retry_rewrite, "decline": decline,
        "generate": generate, "output_guard": output_guard, "after_grade": after_grade,
    }
