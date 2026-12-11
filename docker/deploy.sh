#!/usr/bin/env bash
# Runs ON THE SERVER (called by the Deploy workflow, or by hand): TAG=<image tag> bash deploy.sh
set -euo pipefail
: "${TAG:?set TAG, for example TAG=sha-1a2b3c4}"
cd "$(dirname "$0")"
export TAG
DC="bash ./dc.sh"

$DC pull
$DC up -d --no-build --remove-orphans          # the `migrate` service runs `alembic upgrade head` first

echo "waiting for the API to become healthy..."
for _ in $(seq 1 60); do
  cid="$($DC ps -q api)"
  status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null || echo starting)"
  if [ "$status" = "healthy" ]; then echo "deployed $TAG: api healthy"; $DC ps; exit 0; fi
  sleep 5
done
echo "api did not become healthy within 5 minutes; last log lines:" >&2
$DC logs --tail 60 api >&2
exit 1
