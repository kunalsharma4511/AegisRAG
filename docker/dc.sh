#!/usr/bin/env bash
# `docker compose` with the right files for THIS server:
#   ./dc.sh ps          ./dc.sh logs -f api          ./dc.sh exec api python -m scripts.create_user --help
set -euo pipefail
cd "$(dirname "$0")"
FILES="-f docker-compose.yml -f docker-compose.prod.yml"
[ -f ../secrets/gcp-service-account.json ] && FILES="$FILES -f docker-compose.vertex.yml"
grep -qs '^DOMAIN=.' .env && FILES="$FILES -f docker-compose.https.yml"
exec docker compose $FILES "$@"
