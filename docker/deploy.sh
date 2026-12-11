#!/usr/bin/env bash
# Runs ON THE VM (called by the Deploy workflow, or by hand from the docker/ folder):  bash deploy.sh
# Builds the images on this machine from the checked-out code, then waits for the API to be healthy.
set -euo pipefail
cd "$(dirname "$0")"

DC="docker compose"

# `migrate` runs `alembic upgrade head` first; if it fails, `up` fails and the script stops here.
$DC up -d --build --remove-orphans

echo "waiting for the API to become healthy..."
for _ in $(seq 1 120); do
  cid="$($DC ps -q api)"
  status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null || echo starting)"
  if [ "$status" = "healthy" ]; then
    echo "deployed $(git rev-parse --short HEAD): api healthy"
    $DC ps
    exit 0
  fi
  sleep 5
done
echo "api did not become healthy within 10 minutes; last log lines:" >&2
$DC logs --tail 60 api >&2
exit 1
