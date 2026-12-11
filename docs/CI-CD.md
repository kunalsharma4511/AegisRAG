# CI/CD

GitHub Actions. Nothing here has run yet: expect the first run to need small fixes, and read the logs.

## What runs when

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` / backend | every pull request, push to `main`, tag `v*` | installs dependencies (CPU torch, like the Docker image), lints for syntax errors and undefined names, checks the migrations form one chain and render as SQL, runs `pytest` |
| `ci.yml` / frontend | same | `npm ci`, type check, production build |
| `ci.yml` / publish | push to `main` or a `v*` tag, only after both jobs above pass | builds the backend and frontend images and pushes them to GitHub Container Registry (`ghcr.io/<owner>/aegisrag-backend|frontend`, tags `sha-<commit>`, `latest` on main, the tag name for releases) |
| `deploy.yml` | manual ("Run workflow"), you choose the image tag | SSH to your server, pull the images, restart with Docker Compose, wait for the API to be healthy |
| `security.yml` | weekly and manual | `npm audit` and `pip-audit` (the latter needs `backend/requirements.lock`) |
| Dependabot | weekly | pull requests for pip, npm and GitHub Actions updates |

Deployment is manual on purpose: the evaluation set (`python -m scripts.evaluate`) and the load test need live
LLM access and a running stack, so a person should run them before a release.

## One-time setup

1. **Create the repository and check what you are about to commit.** From the project root:
   ```powershell
   git init -b main
   git add .
   git status --short | Select-String "\.env|secrets|venv|node_modules|service-account"
   ```
   The last command must print NOTHING. If it prints anything, fix `.gitignore` before committing.
   ```powershell
   git commit -m "Initial commit"
   ```
   Create an empty repository on GitHub, add it as `origin`, and push.
2. **Commit the lock files** so builds are reproducible: `frontend/package-lock.json` (CI uses `npm ci` and fails
   without it) and `backend/requirements.lock`:
   ```powershell
   cd docker
   docker compose run --rm --no-deps --entrypoint sh api -c "pip freeze | grep -v ' @ '" | Set-Content -Encoding ascii ..\backend\requirements.lock
   ```
3. **Protect `main`** (Settings, Branches): require a pull request and the checks `backend` and `frontend`.
4. **GitHub Container Registry:** the first push creates private packages. That is what you want; the server
   logs in to pull them.
5. **Environment `production`** (Settings, Environments): add yourself as a required reviewer, so a deployment
   waits for your approval.

## Deploying to a server

The full step-by-step guide is [DEPLOY.md](DEPLOY.md). The short version:

The server needs Docker with the Compose plugin and a clone of the repository.

1. Clone the repository to a folder such as `/opt/aegisrag` and create `backend/.env` there (real values, never in git).
2. Create `docker/.env` with `GHCR_OWNER=<your GitHub name, lower case>` and `COOKIE_SECURE=true` (once HTTPS is in front).
3. If you use Vertex AI, put the key at `secrets/gcp-service-account.json` on the server (`deploy.sh` adds the override automatically).
4. Let the server pull private images: `docker login ghcr.io` with a personal access token that has only `read:packages`.
5. Put HTTPS in front of the frontend (a reverse proxy such as Caddy or nginx that sets `X-Forwarded-For`). Not included yet.
6. Repository secrets (Settings, Secrets and variables, Actions) for `deploy.yml`:

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | server address |
| `DEPLOY_USER` | the SSH user (not root) |
| `DEPLOY_APP_DIR` | for example `/opt/aegisrag` |
| `DEPLOY_SSH_KEY` | a private key used ONLY for deployments (generate a new one; add its public half to the server's `authorized_keys`) |
| `DEPLOY_KNOWN_HOSTS` | the server's host key line: run `ssh-keyscan -t ed25519 <host>` on your own machine and compare the fingerprint with the server's before pasting |

7. Run "Deploy" with the tag you want (`sha-...`, `v1.0.0` or `latest`).

**Rollback:** run Deploy again with the previous tag. Database migrations only move forward, so take a database
backup (Supabase) before releasing a schema change, and write migrations so the previous version still works with them.

## What this does not cover

- Quality and isolation checks against real models (`scripts.evaluate`, `scripts.loadtest`): run them by hand against staging before a release.
- A staging environment, HTTPS, backups and monitoring: separate work.
- Actions are pinned to major versions and kept current by Dependabot; pinning to commit hashes is stricter.
- The backend image is large (models are baked in). The first build is slow; later builds use the Actions cache.
