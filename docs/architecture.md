# Enterprise Agentic RAG: System Architecture

## Confirmed decisions

- **PII at ingestion:** tag-only. Presidio records detected entity types in chunk metadata and does not redact stored text. The output guardrail still masks PII in answers.
- **Admin access:** `admin` sees all documents (the retrieval filter always includes `admin` in the effective roles).
- **Access control:** roles are the sole access control. `department` is descriptive metadata only.
- **Demo accounts:** seeded users with a shared demo password, enabled only when `APP_ENV=development`.

## Architecture diagram

```
                              ┌─────────────────────────────┐
                              │   Next.js (App Router, TS)  │
                              │ Login │ Chat(SSE) │ Doc Admin│
                              └──────────────┬──────────────┘
                                             │ HTTPS + JWT (Bearer)
┌────────────────────────────────────────────▼─────────────────────────────────────┐
│                               FastAPI  (stateless, N replicas)                    │
│  Middleware: CORS → JWT verify → RBAC deps → Rate limit (Redis) → Langfuse trace  │
│                                                                                   │
│  /auth/*   /documents/* (admin,hr)   /chat/stream (SSE)   /health                 │
└──────┬──────────────────────┬─────────────────────────────────┬───────────────────┘
       │ enqueue job          │ CRUD                            │ query flow
       │                      │                                 ▼
       │                      │        ┌────────────────── LangGraph State Machine ───────────────────┐
       │                      │        │                                                              │
       │                      │        │ [1 Input Guardrail]  LLM Guard (injection/scope) + Presidio  │
       │                      │        │         │ blocked ──────────────────────► safe refusal ──┐   │
       │                      │        │         ▼                                                │   │
       │                      │        │ [2 Router] Groq llama-3.1-8b-instant                      │   │
       │                      │        │    rag_search │ clarify ─► ask user ─┐ │ out_of_scope ─►──┤   │
       │                      │        │         ▼                            │                   │   │
       │                      │        │ [3 Query Transform] rewrite / decompose into sub-queries  │   │
       │                      │        │         ▼                                                │   │
       │                      │        │ [4 Hybrid Retriever + Reranker] ◄──────────┐              │   │
       │                      │        │         │                                  │ retry once   │   │
       │                      │        │         ▼                                  │ (rewrite)    │   │
       │                      │        │ [5 Relevance Grader] Groq 8b ─ insufficient┘              │   │
       │                      │        │         │ sufficient        └─ after retry ─► decline ─────┤   │
       │                      │        │         ▼                                                │   │
       │                      │        │ [6 Generator] Gemini flash / Groq 70b, grounded+citations │   │
       │                      │        │         ▼                                                │   │
       │                      │        │ [7 Output Guardrail] Presidio scan/redact ◄──────────────┘   │
       │                      │        └──────────────────────────┬───────────────────────────────────┘
       │                      │                                   │
       │                      │      ╔════════════════════════════▼═══════════════════════════╗
       │                      │      ║        RBAC ENFORCEMENT BOUNDARY (node 4)              ║
       │                      │      ║  roles come ONLY from verified JWT/DB, never from LLM  ║
       │                      │      ║  Qdrant Query API:                                     ║
       │                      │      ║   prefetch[dense, filter]  prefetch[sparse, filter]    ║
       │                      │      ║   filter = must: allowed_roles MatchAny(user_roles)    ║
       │                      │      ║   fusion = RRF → top-K → FlashRank rerank → top 5      ║
       │                      │      ╚════════════════════════════╤═══════════════════════════╝
       │                      │                                   │
       ▼                      ▼                                   ▼
┌──────────────┐   ┌────────────────────┐              ┌────────────────────────┐
│ Redis        │   │ Supabase Postgres  │              │ Qdrant                 │
│ - job queue  │   │ users, roles,      │◄── sync ───► │ dense(384) + sparse    │
│ - sem. cache │   │ user_roles,        │  (doc_id)    │ payload idx:           │
│   (keyed by  │   │ documents(sha256,  │              │ allowed_roles, doc_id, │
│   role-set!) │   │ status), audit_log │              │ department             │
│ - rate limit │   └────────────────────┘              └────────────────────────▲┘
└──────┬───────┘                                                                │
       │ dequeue                                                                │
┌──────▼───────────────── INGESTION FLOW (arq worker, separate container) ──────┴──┐
│ upload → save temp → SHA-256 → Supabase lookup                                    │
│   same hash → skip │ same filename, new hash → delete old points + re-ingest      │
│   new → parse: Docling (pdf/docx/html/md → Markdown, tables kept)                 │
│               Pandas (csv/xlsx → row/schema-aware text)                           │
│        → structure-aware chunker → Presidio scan (tag-only) → embed (bge-small +  │
│          FastEmbed sparse) → upsert Qdrant w/ metadata → status=ready in Supabase │
│ DELETE: remove Qdrant points by doc_id filter + Supabase row (hard delete)        │
└───────────────────────────────────────────────────────────────────────────────────┘

        All nodes ──► Langfuse / Phoenix (spans: guardrail hits, latency per node, retrieval scores)
```

## Security notes

- The semantic cache key must include the user's sorted role-set, otherwise an `hr` user's cached answer could be served to an `employee`.
- Roles are never passed to or decided by an LLM. The retriever takes them from the verified token, injected as graph state by the API.
- The full answer is generated and scanned by Presidio before it is streamed to the client in chunks. Agent step indicators stream live.
