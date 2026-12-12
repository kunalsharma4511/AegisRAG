# AegisRAG

Permission-aware enterprise knowledge assistant: hybrid retrieval over company documents, answers with
citations, and role-based access enforced **inside the vector search query**, so text a user may not
read never reaches the model.

- **Backend:** FastAPI, LangGraph agent, Qdrant (dense + sparse), Supabase Postgres, Redis, Gemini on Vertex AI with Groq as an automatic fallback, Docling, Presidio, LLM Guard, FlashRank.
- **Frontend:** Next.js (App Router) + TypeScript + Tailwind.
- Diagram and data flows: [docs/architecture.md](docs/architecture.md). Past problems and fixes: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Run with Docker

LLM providers

Each pipeline step (`fast`, `grader`, `generator`) is routed to a primary model with a fallback:

| Step | Primary (Vertex AI) | Fallback (Groq) |
|---|---|---|
| fast | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` |
| grader | `gemini-3.5-flash-lite` | `openai/gpt-oss-20b` |
| generator | `gemini-3.5-flash` | `openai/gpt-oss-120b` |

Vertex uses a service account, not an API key:

In Google Cloud, create a service account with the Vertex AI User role and download its JSON key.
Save it as secrets/gcp-service-account.json in the project root. Create this file before starting Compose: if it is missing, Docker creates an empty directory at that path and the API cannot read it. The secrets/ folder is git-ignored.
In backend/.env, set GENERATOR_PROVIDER, FAST_PROVIDER and GRADER_PROVIDER to vertex, plus VERTEX_PROJECT_ID and VERTEX_LOCATION. Do not set VERTEX_CREDENTIALS_FILE there: the compose file sets the in-container path.
Verify the routing, one model at a time, without the silent fallback:

```bash
docker compose exec api python -m scripts.check_llm
```
If a provider is not configured, that step falls back to Groq and the startup log says so.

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

## Create Users

`seed_users` only works with `APP_ENV=development`. In production, create accounts with:
 
```bash
docker compose exec api python -m scripts.create_user --email you@yourcompany.com --name "Your Name" --roles admin
```
 
Roles can be combined, for example `--roles hr,employee`. Never leave demo accounts enabled on a public server.
 
---
## Evaluation

`scripts/evaluate.py` runs 20 end-to-end cases across four categories and fails the run on any data leak:
 
| Category | Cases | What it checks |
|---|---|---|
| Retrieval | 12 | Answers with citations for permitted documents |
| RBAC | 4 | Users without access are declined, with no leaked content |
| Masking | 2 | PII is masked in answers |
| Guardrails | 2 | Prompt injection is blocked, off-topic questions are refused |
 
Latest run: **20/20 passed, 0 leaks.**
 
Load test (`scripts/loadtest.py`, 10 concurrent users, 40 requests, mixed roles): all requests returned 200,
**0 cross-role leaks**, 0 degraded answers; median latency 6.4 s, p95 16.7 s (22 of 40 were cache hits).
 
The evaluation logs in through a development-only demo login, so it needs `APP_ENV=development` and demo
users. Run it locally or against a staging copy, never against production data.
 
---

## Deploy to a server

Production runs on a single Linux VM (Google Compute Engine, 4 vCPU / 16 GB, Ubuntu 24.04) with Docker Compose
behind Caddy, which obtains and renews the HTTPS certificate automatically.
 
1. Install Docker, clone the repository, and add `backend/.env`, `docker/.env` (`COOKIE_SECURE=true`) and
   `secrets/gcp-service-account.json` by hand. They are not in git.
2. Publish only Caddy's ports (80/443). The frontend binds to `127.0.0.1:3000` and Caddy proxies to it.
3. Start the stack:
 
```bash
cd docker
bash deploy.sh
```
 
### Deploying from GitHub
 
The **Deploy** workflow (Actions tab, manual run) connects over SSH, checks out the chosen branch, tag or commit,
and runs `deploy.sh`, which rebuilds the images and waits until the API is healthy. The `production`
environment can require a reviewer's approval.
 
**Rollback:** run the workflow again with an earlier commit SHA.
 
Required repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_APP_DIR` (the repository root on the server),
`DEPLOY_SSH_KEY` (a key used only for deployments) and `DEPLOY_KNOWN_HOSTS`.
 
Do not edit tracked files directly on the server: uncommitted changes make the next deploy stop.
 
---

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
