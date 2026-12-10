# AegisRAG

Permission-aware enterprise knowledge assistant: hybrid retrieval over company documents, answers with
citations, and role-based access enforced **inside the vector search query**, so text a user may not
read never reaches the model.

- **Backend:** FastAPI, LangGraph agent, Qdrant (dense + sparse), Supabase Postgres, Redis, Groq / Gemini,
  Docling, Presidio, LLM Guard, FlashRank.
- **Frontend:** Next.js (App Router) + TypeScript + Tailwind.
- Diagram and data flows: [docs/architecture.md](docs/architecture.md). Past problems and fixes: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Run with Docker

```bash
cp backend/.env.example backend/.env     # fill in JWT_SECRET, DATABASE_URL, QDRANT_*, GROQ_API_KEY, ...
cp docker/.env.example docker/.env
cd docker
docker compose up --build                # first build is slow: it bakes the ML models into the image
```

Open http://localhost:3000. Services: `redis`, `migrate` (runs `alembic upgrade head` once), `api`, `worker`,
`frontend` (optional `qdrant` with `--profile local-qdrant`). Scale ingestion with `--scale worker=3`.
Keep inline `# comments` out of `backend/.env` when using Compose.

## Run locally (development)

```powershell
# backend (Python 3.12, from the backend folder)
pip install -e ".[dev]"
python -m spacy download en_core_web_lg
alembic upgrade head
python -m scripts.seed_users             # dev only (APP_ENV=development)
uvicorn app.main:app --reload            # terminal 1
arq app.ingestion.worker.WorkerSettings  # terminal 2
# frontend (Node 20.9+, from the frontend folder)
copy .env.example .env.local
npm install
npm run dev                              # http://localhost:3000
```

## Operations

| Task | Command (from `backend/`) |
|---|---|
| Apply database migrations | `alembic upgrade head` |
| What is stored per document, orphans | `python -m scripts.inspect_docs` |
| Remove points of deleted/unknown documents | `python -m scripts.purge_orphans` (`--delete` to apply) |
| Rebuild one document | `POST /documents/{id}/reindex` (or the Re-index button) |
| Tests | `pytest` |

## Security model

- **Access control:** roles come from the database on every request (never from the token or an LLM) and
  are applied as a `must` filter in the Qdrant query. Admin visibility comes from `admin` being stored on
  every document, so the filter has no bypass.
- **PII:** masked before text goes to Groq/Gemini (queries, chunks), in answers, and in citation snippets.
  Masking is pattern- and model-based and best effort.
- **Guardrails:** LLM Guard prompt-injection scan on input; the pipeline fails closed if a guard breaks.
- **Cache:** keyed by role set and a knowledge-base version that changes on every document change.
- **Chat history:** stored masked, readable only by its owner, hidden on replay if the user lost access to a
  cited document, deleted after `CHAT_RETENTION_DAYS` idle days, deletable by the user.
- **Sessions:** JWT in an `httpOnly` cookie set by the Next.js server; the API is called through its proxy
  (same-origin checks on unsafe methods). Login and chat are rate limited.

## Known limitations

- A JWT cannot be revoked before it expires (logout only clears the cookie). A Redis deny-list would fix that.
- No Content-Security-Policy header yet (Next.js needs nonces for a strict one).
- Documents are scanned for personal data, not for hidden prompt-injection text.
- Uploads live on a shared volume; use object storage before running API and workers on separate hosts.
- Per-IP login limits need a trusted `X-Forwarded-For` (a reverse proxy in front of the frontend).
